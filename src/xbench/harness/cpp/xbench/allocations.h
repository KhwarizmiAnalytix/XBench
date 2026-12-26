// SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

#pragma once

/// Counts what the benchmark program allocates with `new`. Include it in one source file of the
/// program, and only there: it replaces the allocation functions of the whole program.
///
///     xbench::runner bench("curves", "cpp");
///     xbench::count_allocations(bench);
///
/// It does not see std::malloc, nor what a DLL allocates on Windows.

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <new>

#if defined(_WIN32)
#include <malloc.h>
#endif

#include "xbench/xbench.h"

namespace xbench
{
namespace detail
{
inline std::atomic<std::uint64_t> allocations{0};
inline std::atomic<std::uint64_t> allocated_bytes{0};

inline void* allocate(std::size_t size, std::size_t alignment)
{
    size = std::max<std::size_t>(size, 1);
    for (;;)
    {
        void* memory = nullptr;
        if (alignment == 0)
        {
            memory = std::malloc(size);  // NOLINT(cppcoreguidelines-no-malloc)
        }
        else
        {
#if defined(_WIN32)
            memory = _aligned_malloc(size, alignment);
#else
            if (posix_memalign(&memory, std::max(alignment, sizeof(void*)), size) != 0)
            {
                memory = nullptr;
            }
#endif
        }
        if (memory != nullptr)
        {
            allocations.fetch_add(1, std::memory_order_relaxed);
            allocated_bytes.fetch_add(size, std::memory_order_relaxed);
            return memory;
        }
        const std::new_handler handler = std::get_new_handler();
        if (handler == nullptr)
        {
            throw std::bad_alloc();
        }
        handler();
    }
}

inline void release(void* memory) noexcept
{
    std::free(memory);  // NOLINT(cppcoreguidelines-no-malloc)
}

inline void release_aligned(void* memory) noexcept
{
#if defined(_WIN32)
    _aligned_free(memory);
#else
    release(memory);
#endif
}
}  // namespace detail

/// Makes `bench` record how often a call allocates, and how many bytes.
inline void count_allocations(runner& bench)
{
    bench.counter("allocations", [] { return static_cast<double>(detail::allocations.load()); });
    bench.counter(
        "allocated_bytes", [] { return static_cast<double>(detail::allocated_bytes.load()); });
}
}  // namespace xbench

// The other forms, for arrays and without exceptions, call these.
void* operator new(std::size_t size)
{
    return xbench::detail::allocate(size, 0);
}
void* operator new(std::size_t size, std::align_val_t alignment)
{
    return xbench::detail::allocate(size, static_cast<std::size_t>(alignment));
}
void operator delete(void* memory) noexcept
{
    xbench::detail::release(memory);
}
void operator delete(void* memory, std::size_t /*size*/) noexcept
{
    xbench::detail::release(memory);
}
void operator delete(void* memory, std::align_val_t /*alignment*/) noexcept
{
    xbench::detail::release_aligned(memory);
}
void operator delete(void* memory, std::size_t /*size*/, std::align_val_t /*alignment*/) noexcept
{
    xbench::detail::release_aligned(memory);
}
