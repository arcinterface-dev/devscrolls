---
title: Still Using useMemo and React.memo in React 19? Meet React Compiler
description: React Compiler automatically memoizes components and values at build time. I tested it on a small React 19 demo — here is what changed, and what did not.
publishDate: 2026-12-24
category: frontend
tags:
- react
- performance
- typescript
heroImage: /react-compiler-explained-hero.svg
heroImageAlt: React Compiler automatically memoizing components instead of manual useMemo, useCallback and React.memo
draft: false
canonical: https://devscrolls.dev/articles/react-compiler-explained/
---

I wrapped everything in `useMemo`.

`useCallback` everywhere.

`React.memo` on half my components.

Dependency arrays in every code review.

That is the boilerplate tax of React performance. Not the hard bugs. Just noise. Wrapper after wrapper, so a child component does not re-render when nothing about it changed.

Then I tried React Compiler on a small React 19 demo.

Same code. No manual memoization.

The child rendered once. Not six times.

Let me show you what I tested, how it works, and where you still need to be careful.

## The problem we keep solving by hand

Imagine a parent with a counter, and a child that only displays user information.

```tsx
import { useState } from "react";

function Parent() {
  const [count, setCount] = useState(0);
  const user = { name: "John", age: 25 };

  return (
    <>
      <button onClick={() => setCount(count + 1)}>
        Count: {count}
      </button>
      <UserProfile user={user} />
    </>
  );
}

function UserProfile({ user }) {
  console.log("UserProfile rendered");
  return <h2>{user.name}</h2>;
}
```

Click the counter five times.

The parent re-renders. A new `user` object is created. The child receives a new reference, so it renders again — even though John's name never changed.

That is why we learned the manual toolkit:

- **`React.memo`** — skip a component render when props are shallowly equal.
- **`useMemo`** — cache a value or expensive calculation between renders.
- **`useCallback`** — cache a function reference between renders.

Useful tools. But we had to decide where to apply them, maintain dependency arrays, and review them forever. Miss one spot and the optimization silently stops working.

## Meet React Compiler

React Compiler is a build-time tool from the React team. It analyzes your components and hooks, understands the data flow, and applies memoization automatically where it is safe.

It was introduced in 2024 and reached its stable 1.0 release on 7 October 2025.

The mental model shift is simple:

**Before:** I decide what to memoize, and I maintain it.

**After:** I write normal React code. The compiler memoizes routine values, functions, and component output for me.

Upgrading to React 19 alone does not enable it. You still install and configure the compiler in your build.

## What I actually tested

I did not test this in a production app. I built the counter example above as a small React 19 demo, counted child renders, then compiled the same component with `babel-plugin-react-compiler` 1.0.

Mount, then five clicks:

| Setup | `UserProfile` renders |
| --- | --- |
| No compiler, no manual memoization | **6** |
| React Compiler, no manual memoization | **1** |

No `useMemo`. No `React.memo`. The compiler identified that `user` did not need a new identity on every render, and the child output could be reused.

That one result explains the whole pitch better than any diagram. The boilerplate I used to write by hand became the compiler's job.

## How it works

React Compiler runs during your build, not in the browser.

```text
Your React code
      ↓
Build process
      ↓
React Compiler analyzes components, hooks, and data flow
      ↓
Automatic memoization where it is safe
      ↓
Optimized JavaScript
      ↓
Browser runs your app
```

It can memoize more granularly than wrapping a whole component in `React.memo`. Values, object references, function references, and pieces of JSX can be cached based on what actually changed.

There is one condition, and it matters: **your components must follow the Rules of React.** Pure render functions. No mutating props or state during render. Hooks called consistently. If a component breaks the rules, the compiler skips it instead of guessing.

That is not a limitation to fear. It is a forcing function for code that was already supposed to be written that way.

## How to enable it

Install the compiler:

```bash
npm install -D babel-plugin-react-compiler
```

**Next.js** — enable it in your config:

```ts
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactCompiler: true,
};

export default nextConfig;
```

**Vite** — add the Babel plugin through `@vitejs/plugin-react`. The exact configuration depends on your plugin version, because newer versions changed their Babel integration, so match it against the official installation guide for your setup:

```js
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [
    react({
      babel: {
        plugins: ["babel-plugin-react-compiler"],
      },
    }),
  ],
});
```

**React 17 and 18** — you do not need to upgrade first. Install the runtime package and set the compiler target:

```bash
npm install -D babel-plugin-react-compiler
npm install react-compiler-runtime
```

```js
module.exports = {
  plugins: [
    ["babel-plugin-react-compiler", { target: "18" }],
  ],
};
```

For React 17, change the target to `"17"`. Make sure the compiler runs before other Babel transformations.

To verify it is working, open React DevTools. Compiler-optimized components show a **Memo ✨** badge. The compiler rules also ship with `eslint-plugin-react-hooks`, so your linter can flag Rules of React violations before the compiler silently skips a component.

## Should you delete every useMemo now?

No.

`useMemo`, `useCallback`, and `React.memo` are not deprecated. Keep manual memoization when:

- A memoized value is an Effect dependency and its identity matters.
- You need precise control over one expensive calculation.
- The code is not compiled — a library, or a component the compiler skips.

And if your project already has manual memoization everywhere, do not delete it in one big commit. Enable the compiler, test, profile, then remove wrappers gradually where they no longer earn their place.

For new code, my direction is clear: write plain React first. Reach for manual memoization only with a specific reason.

## The takeaway

For years, React performance meant remembering to wrap things.

Wrap the value. Wrap the function. Wrap the component. Review the dependency array.

React Compiler moves that routine work to the build. My demo went from six child renders to one, with less code than the manual version — not more.

Understanding rendering still matters. Profiling still matters. But the boilerplate noise? That is finally optional.

Save this before your next React 19 upgrade.

## Resources

- [React Compiler documentation](https://react.dev/learn/react-compiler)
- [Installation guide](https://react.dev/learn/react-compiler/installation)
- [React Compiler 1.0 announcement](https://react.dev/blog/2025/10/07/react-compiler-1)
- [Configuration reference](https://react.dev/reference/react-compiler/configuration)
