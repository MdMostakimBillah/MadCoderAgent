#!/usr/bin/env python3
"""
core.decorators - Reusable Decorators for Antigravity AI System Agent
====================================================================
Provides robust, battle-tested decorators for:
- @safe_call: Exception shielding with fallback values and optional logging.
- @measure_time: High-precision execution benchmarking.
- @debounce: Rate-limiting rapid successive UI or I/O events.
- @require_authorized_user: Telegram bot access verification.
- @glib_idle: Safe dispatch of UI updates to GTK main loop.
- @ttl_cache: Lightweight in-memory caching with time-to-live expiration.
- @retry: Automatic retry with exponential backoff for network or I/O calls.
"""

import functools
import logging
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple, TypeVar, cast

F = TypeVar("F", bound=Callable[..., Any])
logger = logging.getLogger("AntigravityCore")


def safe_call(default: Any = None, log_level: int = logging.WARNING) -> Callable[[F], F]:
    """
    Decorator that shields function execution from uncaught exceptions,
    logging the incident and returning a safe fallback value.
    """
    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return func(*args, **kwargs)
            except Exception as exc:
                logger.log(log_level, f"[{func.__name__}] Exception shielded: {exc}")
                return default
        return cast(F, wrapper)
    return decorator


def measure_time(callback: Optional[Callable[[str, float], None]] = None) -> Callable[[F], F]:
    """
    Decorator that benchmarks function execution latency and either prints or
    calls the provided callback with (function_name, elapsed_seconds).
    """
    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            start = time.perf_counter()
            try:
                return func(*args, **kwargs)
            finally:
                elapsed = time.perf_counter() - start
                if callback:
                    callback(func.__name__, elapsed)
                else:
                    logger.debug(f"⏱️ [{func.__name__}] Latency: {elapsed * 1000:.2f} ms")
        return cast(F, wrapper)
    return decorator


def debounce(wait_seconds: float) -> Callable[[F], F]:
    """
    Decorator that ensures a function is not invoked more frequently than wait_seconds.
    Subsequent calls within the window are ignored or throttled.
    """
    def decorator(func: F) -> F:
        last_called: float = 0.0
        lock = threading.Lock()

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            nonlocal last_called
            with lock:
                now = time.time()
                if now - last_called >= wait_seconds:
                    last_called = now
                    return func(*args, **kwargs)
            return None
        return cast(F, wrapper)
    return decorator


def require_authorized_user(is_authorized_fn: Callable[[Any], bool], reject_fn: Optional[Callable[..., Any]] = None) -> Callable[[F], F]:
    """
    Decorator for Telegram command handlers to verify user authorization.
    """
    def decorator(func: F) -> F:
        @functools.wraps(func)
        async def wrapper(update: Any, context: Any, *args: Any, **kwargs: Any) -> Any:
            user = update.effective_user if hasattr(update, "effective_user") else None
            user_id = user.id if user else 0
            if not is_authorized_fn(user_id):
                if reject_fn:
                    return await reject_fn(update, context, *args, **kwargs)
                return None
            return await func(update, context, *args, **kwargs)
        return cast(F, wrapper)
    return decorator


def glib_idle(func: F) -> F:
    """
    Decorator to safely execute UI update functions on the GTK/GLib main loop.
    If PyGObject's GLib is available, schedules invocation via GLib.idle_add.
    Otherwise invokes directly.
    """
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            from gi.repository import GLib
            return GLib.idle_add(func, *args, **kwargs)
        except Exception:
            return func(*args, **kwargs)
    return cast(F, wrapper)


def ttl_cache(ttl_seconds: float = 60.0) -> Callable[[F], F]:
    """
    Lightweight in-memory memoization decorator with time-to-live (TTL) expiration.
    Eliminates repetitive disk/network reads without unbounded memory growth.
    """
    def decorator(func: F) -> F:
        cache: Dict[Tuple, Tuple[float, Any]] = {}
        lock = threading.Lock()

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            key = (args, tuple(sorted(kwargs.items())))
            now = time.time()
            with lock:
                if key in cache:
                    ts, val = cache[key]
                    if now - ts < ttl_seconds:
                        return val
            res = func(*args, **kwargs)
            with lock:
                cache[key] = (now, res)
                # Cap cache size to avoid memory bloat
                if len(cache) > 256:
                    # Evict expired entries
                    expired = [k for k, (t, _) in cache.items() if now - t >= ttl_seconds]
                    for k in expired:
                        cache.pop(k, None)
                    if len(cache) > 256:
                        cache.clear()
            return res

        def clear_cache():
            with lock:
                cache.clear()

        setattr(wrapper, "clear_cache", clear_cache)
        return cast(F, wrapper)
    return decorator


def retry(max_attempts: int = 3, delay: float = 1.0, backoff: float = 2.0, exceptions: Tuple[type, ...] = (Exception,)) -> Callable[[F], F]:
    """
    Decorator that retries an operation on failure with exponential backoff.
    """
    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            current_delay = delay
            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as exc:
                    if attempt == max_attempts:
                        logger.error(f"[{func.__name__}] Failed after {max_attempts} attempts: {exc}")
                        raise
                    logger.warning(f"[{func.__name__}] Attempt {attempt} failed ({exc}). Retrying in {current_delay:.1f}s...")
                    time.sleep(current_delay)
                    current_delay *= backoff
        return cast(F, wrapper)
    return decorator

