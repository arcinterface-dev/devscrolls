"""ScrollBot Software Developer Agent.
Performs scoped code planning, patch generation, and strictly 1-shot auto-fix
under hard token budgets (max 10k total ceiling).
"""
import json
import logging
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.ai.factory import get_ai_provider
from app.ai.provider_interface import AIProvider, UsageMetadata
from app.schemas.dev_task import DevTaskPlan, RiskLevel

logger = logging.getLogger(__name__)

# Repository root path for local inspections
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
# Fallback check
if not (REPO_ROOT / "src").exists() and (REPO_ROOT / "myblog" / "src").exists():
    REPO_ROOT = REPO_ROOT / "myblog"

# Hard token budget constants
MAX_PLAN_INPUT_TOKENS = 2500
MAX_PLAN_OUTPUT_TOKENS = 2048
MAX_CODE_INPUT_TOKENS = 6000
MAX_CODE_OUTPUT_TOKENS = 8192
MAX_FIX_INPUT_TOKENS = 3000
MAX_FIX_OUTPUT_TOKENS = 6144
HARD_TASK_TOKEN_CEILING = 15000


class PlanStructuredOutput(BaseModel):
    target_files: List[str] = Field(description="Exact file paths to edit, e.g. ['src/components/Header.astro']")
    action_summary: str = Field(description="Concise 1-3 bullet points describing the change")
    diff_preview: str = Field(description="Very brief 3-8 line preview snippet of the core edit")
    risk_level: RiskLevel = Field(default="Low")


class CodeFileEdit(BaseModel):
    filepath: str
    updated_content: str


class CodeGenerationOutput(BaseModel):
    files: List[CodeFileEdit]
    summary_of_changes: str


class DevSoftwareEngineerAgent:
    """Agent that plans and writes targeted code updates for the DevScrolls blog."""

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

    def _truncate_code_context(self, code: str, max_chars: int = 4000) -> str:
        """Truncates long code files to keep token costs strictly within budget."""
        if len(code) <= max_chars:
            return code
        return code[:max_chars] + "\n\n/* ... [Remainder truncated for token efficiency] ... */"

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
        """Generates a scoped implementation plan for the given goal."""
        file_list_str = (
            "\n".join(f"- {p}" for p in repo_files[:90])
            if repo_files
            else (
                "- src/components/Header.astro\n- src/components/Footer.astro\n"
                "- src/components/NewsletterForm.astro\n- src/components/Card.astro\n"
                "- src/components/ThemeToggle.astro\n- src/components/arcade/ArcadeHub.tsx\n"
                "- src/layouts/BaseLayout.astro\n- src/layouts/ArticleLayout.astro\n"
                "- src/layouts/ToolLayout.astro\n- src/styles/global.css"
            )
        )

        system_prompt = (
            "You are a Senior Full-Stack & Astro Architect for the DevScrolls engineering blog. "
            "DevScrolls is built with Astro 7, React 19, Tailwind CSS, and TypeScript. "
            "Analyze the user's task and identify the MINIMAL exact set of existing files (1 or 2 at most) to touch. "
            "Keep the action summary concise and risk assessment realistic.\n\n"
            f"Verified Repository Files:\n{file_list_str}"
        )

        guidance_block = (
            f"\n\n<author_guidance>\n{extra_prompt.strip()}\n</author_guidance>\n"
            "Incorporate this explicit author guidance carefully without violating site architecture."
            if extra_prompt and extra_prompt.strip()
            else ""
        )

        user_prompt = (
            f"Goal: {goal}{guidance_block}\n\n"
            "Identify the exact existing file path(s) from the verified list and outline the precise changes needed. "
            "Do NOT invent imaginary files or rewrite unrelated files."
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
        """Produces updated complete file contents for each target file.
        Returns: (modified_files_dict, summary, tokens_used).
        """
        file_contexts = {}
        for fpath in target_files:
            content = (preloaded_files or {}).get(fpath) or self._read_local_file(fpath)
            if not content and remote_file_fetcher:
                fetched = await remote_file_fetcher(fpath.lstrip("/\\"))
                if fetched:
                    content = fetched[0]
            if content:
                file_contexts[fpath] = self._truncate_code_context(content, max_chars=8000)

        if not file_contexts:
            raise RuntimeError(
                f"Could not fetch content for any target file: {target_files}. "
                "Verify target file paths or provide exact file paths via extra guidance."
            )

        system_prompt = (
            "You are a Senior Astro and TypeScript Engineer. "
            "You write production-ready, clean, error-free Astro, React, and CSS code. "
            "Modify the provided file(s) to fulfill the user's goal. "
            "Output the COMPLETE file content for each modified file so it can be committed directly. "
            "Never use placeholder comments like '// rest of code stays the same'."
        )

        context_str = "\n\n".join(
            [f"--- FILE: {p} ---\n{c}" for p, c in file_contexts.items()]
        )

        guidance_block = (
            f"\n\n<author_guidance>\n{extra_prompt.strip()}\n</author_guidance>\n"
            if extra_prompt and extra_prompt.strip()
            else ""
        )

        user_prompt = (
            f"Goal: {goal}{guidance_block}\n\n"
            f"Existing Code Context:\n{context_str}\n\n"
            "Return the full updated content for each file that needs changes."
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
            modified_files = {item.filepath: item.updated_content for item in structured.files if item.updated_content.strip()}
            if not modified_files:
                raise RuntimeError("Model returned an empty patch with no file modifications.")
            summary = structured.summary_of_changes
            return modified_files, summary, tokens_used
        except Exception as e:
            logger.error(f"Code generation error: {e}")
            raise RuntimeError(f"Failed to generate code patch: {e}")

    async def run_one_shot_autofix(
        self,
        goal: str,
        filepath: str,
        buggy_code: str,
        error_log: str,
    ) -> Tuple[Optional[str], int]:
        """Strictly 1-shot auto-fix attempt.
        Takes ONLY the last 20 lines of compiler errors and the buggy code.
        Returns (fixed_code, tokens_used).
        """
        # Truncate error log to last 20 lines to protect token budget
        error_lines = error_log.strip().splitlines()
        tail_errors = "\n".join(error_lines[-20:])

        system_prompt = (
            "You are an Astro and TypeScript build fixer. "
            "An Astro build or TypeScript check failed. "
            "Given the compiler error and the buggy file, fix the exact error. "
            "Return ONLY the complete fixed file content inside a markdown code block."
        )

        user_prompt = (
            f"Goal: {goal}\n"
            f"File: {filepath}\n\n"
            f"Compiler Error:\n```\n{tail_errors}\n```\n\n"
            f"Buggy Code:\n```\n{self._truncate_code_context(buggy_code, max_chars=3500)}\n```\n\n"
            "Output the complete corrected file."
        )

        try:
            raw_text, usage = await self.provider.generate_text(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=0.1,
                max_tokens=MAX_FIX_OUTPUT_TOKENS,
            )
            tokens_used = usage.input_tokens + usage.output_tokens

            # Extract code block if present
            code_match = re.search(r"```(?:astro|typescript|tsx|jsx|css|html)?\n(.*?)```", raw_text, re.DOTALL)
            fixed_code = code_match.group(1).strip() if code_match else raw_text.strip()
            return fixed_code, tokens_used
        except Exception as e:
            logger.error(f"Auto-fix failed: {e}")
            return None, 500


dev_software_agent = DevSoftwareEngineerAgent()
