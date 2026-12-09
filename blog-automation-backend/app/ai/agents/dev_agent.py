"""ScrollBot Software Developer Agent.
Performs scoped code planning, targeted search-and-replace patch generation,
and strictly 1-shot auto-fix without truncating large components.
"""
import logging
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.ai.factory import get_ai_provider
from app.ai.provider_interface import AIProvider
from app.schemas.dev_task import DevTaskPlan, RiskLevel

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
if not (REPO_ROOT / "src").exists() and (REPO_ROOT / "myblog" / "src").exists():
    REPO_ROOT = REPO_ROOT / "myblog"

MAX_PLAN_OUTPUT_TOKENS = 4096
MAX_CODE_OUTPUT_TOKENS = 8192
MAX_FIX_OUTPUT_TOKENS = 6144


class PlanStructuredOutput(BaseModel):
    target_files: List[str] = Field(description="Exact existing file paths to edit from Verified Repository Files")
    action_summary: str = Field(description="Concise 1-3 bullet points describing the change")
    diff_preview: str = Field(description="Very brief 3-8 line preview snippet of the core edit")
    risk_level: RiskLevel = Field(default="Low")


class CodePatchHunk(BaseModel):
    search_block: str = Field(
        description="Exact verbatim lines copied from the existing file (include 2-3 surrounding context lines)"
    )
    replace_block: str = Field(
        description="Exact replacement lines (use empty string to delete the search_block)"
    )


class CodeFileEdit(BaseModel):
    filepath: str = Field(description="Exact file path matching one of the provided files")
    hunks: List[CodePatchHunk] = Field(default_factory=list)


class CodeGenerationOutput(BaseModel):
    files: List[CodeFileEdit]
    summary_of_changes: str


class DevSoftwareEngineerAgent:
    """Agent that plans and writes targeted code patches for the DevScrolls blog."""

    def __init__(self, provider: Optional[AIProvider] = None):
        self.provider = provider or get_ai_provider("gemini")

    def _read_local_file(self, rel_path: str) -> Optional[str]:
        """Safely reads a local file from the repository if present."""
        clean_path = rel_path.lstrip("/\\")
        target = REPO_ROOT / clean_path
        if target.exists() and target.is_file():
            try:
                return target.read_text(encoding="utf-8")
            except Exception as e:
                logger.warning(f"Could not read local file {target}: {e}")
        return None

    def _extract_code_context(self, code: str, query_text: str, max_chars: int = 35000) -> str:
        """Returns full file if <= max_chars, or relevant line windows around query keywords for huge files."""
        if len(code) <= max_chars:
            return code

        lines = code.splitlines()
        stopwords = {"the", "and", "for", "with", "that", "this", "from", "into", "want", "have", "can", "like", "instead", "some"}
        keywords = [
            w for w in re.findall(r"[a-zA-Z0-9_]{3,}", query_text.lower())
            if w not in stopwords
        ]

        # Collect line ranges: always include header/types (0..80) + +/- 35 lines around matches
        ranges: List[Tuple[int, int]] = [(0, min(len(lines), 80))]
        for idx, line in enumerate(lines):
            low = line.lower()
            if any(kw in low for kw in keywords):
                ranges.append((max(0, idx - 35), min(len(lines), idx + 45)))

        # Merge overlapping ranges
        ranges.sort()
        merged: List[Tuple[int, int]] = []
        for s, e in ranges:
            if not merged or s > merged[-1][1] + 5:
                merged.append((s, e))
            else:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))

        chunks: List[str] = []
        total_len = 0
        for s, e in merged:
            snippet = "\n".join(lines[s:e])
            header = f"// --- Lines {s + 1}-{e} of {len(lines)} ---\n"
            piece = header + snippet
            if total_len + len(piece) > max_chars:
                break
            chunks.append(piece)
            total_len += len(piece)

        return "\n\n".join(chunks)

    @staticmethod
    def _apply_hunks(original_content: str, hunks: List[CodePatchHunk], filepath: str) -> str:
        """Applies search-and-replace hunks cleanly against original file content."""
        updated = original_content
        applied = 0
        for hunk in hunks:
            src = hunk.search_block
            if not src:
                continue
            # Normalize CRLF vs LF differences if needed
            norm_src = src.replace("\r\n", "\n")
            norm_updated = updated.replace("\r\n", "\n")
            if src in updated:
                updated = updated.replace(src, hunk.replace_block, 1)
                applied += 1
            elif norm_src in norm_updated:
                norm_rep = hunk.replace_block.replace("\r\n", "\n")
                updated = norm_updated.replace(norm_src, norm_rep, 1)
                applied += 1
            else:
                raise RuntimeError(
                    f"Patch search_block did not match any lines in '{filepath}':\n{src[:200]}"
                )
        if applied == 0:
            raise RuntimeError(f"No valid search-and-replace hunks were applied for '{filepath}'.")
        return updated

    async def generate_plan(
        self,
        task_id: str,
        user_id: int,
        chat_id: int,
        goal: str,
        remote_file_fetcher=None,
        repo_files: Optional[List[str]] = None,
        extra_prompt: Optional[str] = None,
    ) -> Tuple[DevTaskPlan, int]:
        """Generates a scoped implementation plan grounded in real repository file paths."""
        file_list_str = (
            "\n".join(f"- {p}" for p in repo_files[:200])
            if repo_files
            else (
                "- src/components/Header.astro\n- src/components/Footer.astro\n"
                "- src/components/tools/DailyScroll/index.tsx\n- src/pages/tools/daily-scroll.astro\n"
                "- src/layouts/BaseLayout.astro\n- src/layouts/ToolLayout.astro"
            )
        )

        system_prompt = (
            "You are a Senior Full-Stack & Astro Architect for the DevScrolls engineering blog. "
            "DevScrolls is built with Astro 7, React 19, and TypeScript with CSS Modules. "
            "Analyze the user's task and pick ONLY existing file paths from the Verified Repository Files list below "
            "(note: Astro pages in src/pages/ wrap React components in src/components/tools/...; target the actual implementation component). "
            "Do NOT invent new directories or guess filenames not present in the list.\n\n"
            f"Verified Repository Files:\n{file_list_str}"
        )

        guidance_block = (
            f"\n\n<author_guidance>\n{extra_prompt.strip()}\n</author_guidance>\n"
            if extra_prompt and extra_prompt.strip()
            else ""
        )

        user_prompt = (
            f"Goal: {goal}{guidance_block}\n\n"
            "Select the exact 1-2 existing file path(s) from Verified Repository Files and summarize the changes."
        )

        structured, usage = await self.provider.generate_structured(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_schema=PlanStructuredOutput,
            temperature=0.2,
            max_tokens=MAX_PLAN_OUTPUT_TOKENS,
        )
        tokens_used = usage.input_tokens + usage.output_tokens

        plan = DevTaskPlan(
            task_id=task_id,
            user_id=user_id,
            chat_id=chat_id,
            goal=goal,
            target_files=structured.target_files,
            action_summary=structured.action_summary,
            diff_preview=structured.diff_preview,
            risk_level=structured.risk_level,
            estimated_tokens=tokens_used + 2500,
            status="awaiting_approval",
        )
        return plan, tokens_used

    async def generate_code(
        self,
        goal: str,
        target_files: List[str],
        remote_file_fetcher=None,
        preloaded_files: Optional[Dict[str, str]] = None,
        extra_prompt: Optional[str] = None,
    ) -> Tuple[Dict[str, str], str, int]:
        """Generates targeted search-and-replace hunks and applies them safely to fetched existing files."""
        full_originals: Dict[str, str] = {}
        file_contexts: Dict[str, str] = {}
        query_hint = f"{goal} {extra_prompt or ''}"

        for fpath in target_files:
            content = (preloaded_files or {}).get(fpath) or self._read_local_file(fpath)
            if not content and remote_file_fetcher:
                fetched = await remote_file_fetcher(fpath.lstrip("/\\"))
                if fetched:
                    content = fetched[0]
            if content:
                full_originals[fpath] = content
                file_contexts[fpath] = self._extract_code_context(content, query_hint, max_chars=35000)

        if not full_originals:
            raise RuntimeError(
                f"Could not fetch existing content for target_files: {target_files}. "
                "Add guidance specifying exact paths from the repository."
            )

        system_prompt = (
            "You are a Senior Astro and TypeScript Engineer. "
            "You will modify ONLY the provided existing file(s) using exact search-and-replace hunks. "
            "RULES:\n"
            "1. Every `filepath` MUST match one of the provided files verbatim. NEVER invent new files.\n"
            "2. Every `search_block` MUST be copied verbatim from the provided code context with 2-3 surrounding lines.\n"
            "3. Only replace the exact sections required for the goal; keep all surrounding logic untouched."
        )

        context_str = "\n\n".join(
            [f"=== FILE: {p} ===\n{c}" for p, c in file_contexts.items()]
        )

        guidance_block = (
            f"\n\n<author_guidance>\n{extra_prompt.strip()}\n</author_guidance>\n"
            if extra_prompt and extra_prompt.strip()
            else ""
        )

        user_prompt = (
            f"Goal: {goal}{guidance_block}\n\n"
            f"Existing File Contents:\n{context_str}\n\n"
            "Return targeted search-and-replace hunks for the existing file(s)."
        )

        try:
            structured, usage = await self.provider.generate_structured(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_schema=CodeGenerationOutput,
                temperature=0.1,
                max_tokens=MAX_CODE_OUTPUT_TOKENS,
            )
            tokens_used = usage.input_tokens + usage.output_tokens

            modified_files: Dict[str, str] = {}
            for item in structured.files:
                matched_key = next(
                    (k for k in full_originals if k.lstrip("/\\") == item.filepath.lstrip("/\\")),
                    None,
                )
                if not matched_key:
                    raise RuntimeError(
                        f"Refused to write unapproved/hallucinated file path '{item.filepath}'. "
                        f"Allowed target files: {list(full_originals.keys())}"
                    )
                modified_files[matched_key] = self._apply_hunks(
                    full_originals[matched_key], item.hunks, matched_key
                )

            if not modified_files:
                raise RuntimeError("Model returned zero file edits.")
            return modified_files, structured.summary_of_changes, tokens_used
        except Exception as e:
            logger.error(f"Code generation error: {e}")
            raise RuntimeError(f"Failed to generate/apply code patch: {e}")

    async def run_one_shot_autofix(
        self,
        goal: str,
        filepath: str,
        buggy_code: str,
        error_log: str,
    ) -> Tuple[Optional[str], int]:
        """Strictly 1-shot auto-fix attempt using search-and-replace hunks or full output."""
        error_lines = error_log.strip().splitlines()
        tail_errors = "\n".join(error_lines[-25:])

        system_prompt = (
            "You are an Astro and TypeScript build fixer. "
            "Given the compiler error and buggy file excerpt, fix ONLY the exact error using targeted search-and-replace hunks."
        )

        user_prompt = (
            f"Goal: {goal}\n"
            f"File: {filepath}\n\n"
            f"Compiler Error:\n```\n{tail_errors}\n```\n\n"
            f"Relevant File Context:\n```\n{self._extract_code_context(buggy_code, tail_errors, max_chars=25000)}\n```"
        )

        try:
            structured, usage = await self.provider.generate_structured(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_schema=CodeFileEdit,
                temperature=0.1,
                max_tokens=MAX_FIX_OUTPUT_TOKENS,
            )
            tokens_used = usage.input_tokens + usage.output_tokens
            fixed = self._apply_hunks(buggy_code, structured.hunks, filepath)
            return fixed, tokens_used
        except Exception as e:
            logger.error(f"Auto-fix failed: {e}")
            return None, 500


dev_software_agent = DevSoftwareEngineerAgent()
