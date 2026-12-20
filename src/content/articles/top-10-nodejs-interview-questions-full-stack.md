---
title: Top 10 Node.js Interview Questions for Full-Stack Roles
description: Master core Node.js runtime mechanics, libuv, the event loop, and concurrency
  models to pass senior full-stack technical interviews.
publishDate: 2026-12-20
category: interviews
tags:
- system-design
- performance
- typescript
heroImage: /top-10-nodejs-interview-questions-full-stack-hero.webp
heroImageAlt: Node.js runtime event loop and thread pool concurrency architecture
  diagram
draft: false
canonical: https://devscrolls.dev/articles/top-10-nodejs-interview-questions-full-stack/
---

If you are a frontend developer trying to expand into full-stack engineering, or an intermediate engineer preparing for your next technical round, this article is for you.

**Specializing solely in frontend or backend leaves engineers vulnerable to modern hiring expectations; cracking full-stack roles requires mastering Node.js runtime internals—specifically the event loop, libuv thread pool mechanics, and microtask scheduling.**

I have been on this exact path myself: working extensively on frontend architectures while systematically pushing deeper into Node.js backend systems. What I observed across recent technical screens is unmistakable. Teams are rarely asking surface-level questions like "how do you write an Express route?" Instead, interviewers drill straight down to how the engine schedules asynchronous execution under high concurrency. If your mental model stops at `async/await`, senior system design screens will expose that gap immediately.

Let's unpack the top 10 Node.js interview questions, breaking past abstractions to understand how the runtime really behaves under the hood.

<nav class="article-toc" aria-label="Question Table of Contents">
  <div class="article-toc-header">
    <span class="article-toc-title">Table of Contents: Jump to a Question</span>
    <span class="article-toc-count">10 Questions</span>
  </div>
  <div class="article-toc-group">
    <div class="article-toc-group-title">Core Concurrency: Threading, libuv, and the Event Loop</div>
    <ol class="article-toc-list">
      <li><a class="article-toc-link" href="#q1-is-nodejs-single-threaded-or-multi-threaded"><span class="article-toc-badge">Q1</span><span>Is Node.js single-threaded or multi-threaded?</span></a></li>
      <li><a class="article-toc-link" href="#q2-how-does-nodejs-handle-thousands-of-concurrent-requests-without-blocking"><span class="article-toc-badge">Q2</span><span>How does Node.js handle thousands of concurrent requests without blocking?</span></a></li>
      <li><a class="article-toc-link" href="#q3-what-is-the-anatomical-breakdown-of-the-libuv-event-loop-phases"><span class="article-toc-badge">Q3</span><span>What is the anatomical breakdown of the libuv Event Loop phases?</span></a></li>
    </ol>
  </div>
  <div class="article-toc-group">
    <div class="article-toc-group-title">Execution Order: Microtasks, Macrotasks, and Timers</div>
    <ol class="article-toc-list" start="4">
      <li><a class="article-toc-link" href="#q4-setimmediate-vs-settimeout-vs-processnexttick-what-wins-the-race"><span class="article-toc-badge">Q4</span><span>setImmediate vs. setTimeout vs. process.nextTick: What wins the race?</span></a></li>
      <li><a class="article-toc-link" href="#q5-what-is-the-priority-difference-between-microtasks-and-macrotasks"><span class="article-toc-badge">Q5</span><span>What is the priority difference between microtasks and macrotasks?</span></a></li>
    </ol>
  </div>
  <div class="article-toc-group">
    <div class="article-toc-group-title">Performance and System Internals Under Load</div>
    <ol class="article-toc-list" start="6">
      <li><a class="article-toc-link" href="#q6-how-do-you-prevent-event-loop-starvation-under-heavy-computational-load"><span class="article-toc-badge">Q6</span><span>How do you prevent event loop starvation under heavy computational load?</span></a></li>
      <li><a class="article-toc-link" href="#q7-what-is-the-role-of-uv_threadpool_size"><span class="article-toc-badge">Q7</span><span>What is the role of UV_THREADPOOL_SIZE?</span></a></li>
      <li><a class="article-toc-link" href="#q8-worker-threads-vs-cluster-module-when-should-you-use-which"><span class="article-toc-badge">Q8</span><span>Worker Threads vs. Cluster Module: When should you use which?</span></a></li>
      <li><a class="article-toc-link" href="#q9-how-do-you-debug-and-detect-memory-leaks-in-a-production-nodejs-service"><span class="article-toc-badge">Q9</span><span>How do you debug and detect memory leaks in a production Node.js service?</span></a></li>
      <li><a class="article-toc-link" href="#q10-what-is-the-exact-execution-lifecycle-of-fsreadfile"><span class="article-toc-badge">Q10</span><span>What is the exact execution lifecycle of <code>fs.readFile</code>?</span></a></li>
    </ol>
  </div>
</nav>

## Why Single-Discipline Developers Are Transitioning to Full-Stack

Pure frontend engineers often treat the server as an opaque black box that yields JSON. But when systems face memory pressure, TCP backpressure, or blocking operations, that abstraction breaks.

Understanding how Node.js manages execution context makes you a stronger system architect. When you know where tasks live—whether on the V8 call stack, the libuv event loop phases, or the OS kernel—you write predictable code across both client and server.

## Core Concurrency: Threading, libuv, and the Event Loop

### Q1: Is Node.js single-threaded or multi-threaded?

The short answer: **Node.js executes JavaScript on a single thread, but the overall runtime is multi-threaded.**

Node.js bundles Google's V8 engine with `libuv`, an asynchronous multi-platform C library. V8 executes your JavaScript code inside a single main execution thread (one Call Stack, one Memory Heap). However, when you perform asynchronous file system I/O, DNS queries, or cryptographic calculations, Node.js delegates that workload off the main thread to `libuv`'s C-level thread pool or directly to asynchronous OS kernel primitives (like `epoll` on Linux, `kqueue` on macOS, or `IOCP` on Windows).

### Q2: How does Node.js handle thousands of concurrent requests without blocking?

Traditional web servers (like Apache) allocate a dedicated OS thread per incoming request. If 5,000 clients connect simultaneously, the OS must manage 5,000 threads, hitting severe RAM limits and wasting CPU cycles on context switching.

Node.js uses a **non-blocking, event-driven reactor pattern**:

1. Incoming requests register non-blocking file descriptors via the OS event demultiplexer (`epoll`/`kqueue`).
2. The single main thread picks up events from the poll queue without sleeping while waiting for network packets or disk blocks.
3. Callbacks fire only when data is fully buffered and ready in memory.

Because the main thread never blocks waiting for network packets, a single process handles thousands of concurrent socket connections with minimal memory overhead.

### Q3: What is the anatomical breakdown of the libuv Event Loop phases?

The event loop is not an infinite JavaScript `while(true)` loop running in user-land; it is a native C loop managed by `libuv`. It moves through six distinct sequential phases:

1. **Timers**: Executes callbacks scheduled by `setTimeout()` and `setInterval()` whose thresholds have expired.
2. **Pending Callbacks**: Executes I/O callbacks deferred to the next loop iteration (e.g., specific system-level socket errors).
3. **Idle, Prepare**: Used internally by the runtime engine for housekeeping between ticks.
4. **Poll**: Retrieves new I/O events from the OS kernel; executes almost all I/O callbacks (except close handlers, timers, and `setImmediate`). If the queue is empty, the loop will pause here waiting for incoming connections.
5. **Check**: Executes callbacks invoked via `setImmediate()`.
6. **Close Callbacks**: Handles socket and handle teardowns (e.g., `socket.on('close', ...)`).

## Execution Order: Microtasks, Macrotasks, and Timers

### Q4: setImmediate vs. setTimeout vs. process.nextTick: What wins the race?

This is one of the most common senior screening traps. Consider this snippet:

```typescript
import fs from 'node:fs';

fs.readFile(__filename, () => {
  setTimeout(() => console.log('1: setTimeout'), 0);
  setImmediate(() => console.log('2: setImmediate'));
  process.nextTick(() => console.log('3: nextTick'));
});
```

The output order is deterministically:
1. `3: nextTick`
2. `2: setImmediate`
3. `1: setTimeout`

Why? Because `fs.readFile` completes in the **Poll phase**. 
- As soon as the I/O callback finishes, Node checks microtask queues, immediately draining `process.nextTick`.
- Next, the event loop advances directly to the **Check phase**, firing `setImmediate`.
- The loop must loop all the way around to the **Timers phase** on the next iteration before `setTimeout` can fire.

*(Note: If executed directly in top-level script scope outside of an I/O callback, the ordering between `setTimeout(..., 0)` and `setImmediate` is non-deterministic, dictated by process startup CPU jitter and OS timer resolution.)*

### Q5: What is the priority difference between microtasks and macrotasks?

Unlike browsers where microtasks drain at the end of each task boundary, Node.js historical nuances required careful handling:

- **Microtasks Queue**: Drained immediately after the currently running operation completes, before the event loop advances to the next phase.
  - **`process.nextTick` Queue**: Highest priority Node microtask. It runs before standard ES6 Promise resolutions.
  - **Promise Queue**: Standard microtasks (`Promise.resolve()`, `queueMicrotask()`).
- **Macrotasks**: Executed inside specific event loop phases (Timers, Poll, Check).

If you recurse `process.nextTick()` calls, you will starve the event loop entirely, preventing it from ever reaching the Poll or Timers phases.

## Performance and System Internals Under Load

### Q6: How do you prevent event loop starvation under heavy computational load?

Because JavaScript runs on a single thread, any synchronous computation running longer than a few milliseconds starves all other requests waiting in the network queue.

Strategies to fix this:
1. **Partitioning**: Split long synchronous arrays using chunked processing with `setImmediate()` to yield control back to the Poll phase between batches.
2. **Offloading**: Push heavy calculations to `worker_threads` or external background queues.
3. **C++ Addons**: Leverage native threads via Node-API.

### Q7: What is the role of UV_THREADPOOL_SIZE?

By default, `libuv` maintains a thread pool with a default size of **4 threads** to handle operations that cannot be completed non-blockingly via OS primitives:
- All `fs` file system operations
- DNS lookups (`dns.lookup`)
- Certain cryptographic modules (`crypto.pbkdf2`, `crypto.randomBytes`)
- Compression tasks (`zlib`)

If 10 concurrent requests arrive requiring `crypto.pbkdf2()`, 6 of them will sit blocked waiting for a free thread in the pool. You can scale this by setting the environment variable before runtime startup:

```bash
UV_THREADPOOL_SIZE=16 node server.js
```

### Q8: Worker Threads vs. Cluster Module: When should you use which?

This distinction is an interview staple for system architecture discussions.

| Mechanism | Memory Architecture | Communication Overhead | Primary Use Case |
| :--- | :--- | :--- | :--- |
| **Cluster Module** | Isolated memory per process (forks separate OS processes) | Inter-Process Communication (IPC / serialization) | Horizontal scaling across multi-core CPUs for I/O bounds |
| **Worker Threads** | Shared memory (`ArrayBuffer`, `SharedArrayBuffer`) within single process | Low-overhead message channels, direct buffer access | CPU-intensive calculations (image resizing, parsing large JSON) |

For formatting large payload traces or debugging authentication payloads without overhead, utility tools like the [DevScrolls JSON Formatter](/tools/json-formatter/) or the [DevScrolls JWT Debugger](/tools/jwt-debugger/) follow these exact low-overhead principles client-side.

### Q9: How do you debug and detect memory leaks in a production Node.js service?

When a Node.js process starts consuming unbounded RAM:
1. **Inspect V8 Heap Snapshots**: Trigger heap dumps via `v8.writeHeapSnapshot()` or start the process with `--inspect`.
2. **Look for Uncleaned Closures and Event Listeners**: Dangling callbacks retained on global objects or unremoved `eventEmitter.on()` listeners are the most common culprits.
3. **Monitor RSS vs. Heap Used**: If `process.memoryUsage().rss` expands while `heapUsed` stays constant, the memory leak is likely in native C++ bindings, buffers, or the `libuv` thread pool.

### Q10: What is the exact execution lifecycle of `fs.readFile`?

Understanding the end-to-end trip of a single file read proves complete full-stack mastery:

1. **V8 Call**: JavaScript executes `fs.readFile('/path/to/file', callback)`.
2. **Node C++ Bindings**: Node's internal binding layer validates parameters and creates an asynchronous wrapper struct wrapping the native file descriptor.
3. **libuv Delegation**: Node passes the read request into `libuv`'s queue.
4. **Thread Pool Execution**: A worker thread from the `libuv` thread pool picks up the task and makes blocking POSIX `read()` system calls to fetch disk sectors into an allocated buffer.
5. **Completion Notification**: Once complete, the worker thread posts an execution event to the main event loop thread via an inter-thread communications pipe.
6. **Poll Phase Resolution**: The main thread's event loop reaches the Poll phase, notices the finished disk operation, transitions the data into a V8 `Buffer`, and calls the original JavaScript callback on the main stack.

## Actionable Mental Models for Interview Success

Your runtime isn't an unpredictable magic box. It is a strictly sequenced state machine coordinating with OS-level thread pools.

When you sit down for your next technical round, ground your explanations in these three principles:
- **Trace the thread**: Always know whether an operation is running on the main V8 stack, `libuv` worker threads, or kernel sockets.
- **Trace the phase**: Identify exactly where in the event loop sequence a callback will be fired.
- **Respect the non-blocking mandate**: Never hold the single main thread hostage with CPU-bound synchronous iterations.

Are you currently transitioning from frontend to full-stack roles, or preparing for senior engineering screens? Explore open senior opportunities on the [DevScrolls Job Board](/jobs/) or start your morning technical drill with the [DevScrolls Daily Scroll](/tools/daily-scroll/). Which Node.js concept tripped you up the most during interviews? Let me know in the comments below.
