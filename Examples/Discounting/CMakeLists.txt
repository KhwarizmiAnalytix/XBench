# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

cmake_minimum_required(VERSION 3.22)
project(Discounting VERSION 1.0 LANGUAGES CXX)
include(CTest)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

add_library(Discounting STATIC src/discounting.cpp)
target_include_directories(Discounting PUBLIC include)

find_package(XBench REQUIRED)
add_executable(DiscountingBenchmark benchmarks/discounting_benchmark.cpp)
target_link_libraries(DiscountingBenchmark PRIVATE Discounting XBench::XBench)

# Languages of the bindings, for example -DDISCOUNTING_LANGUAGES="python;java".
# With none, only the C++ benchmark runs and XBind is not needed.
set(DISCOUNTING_LANGUAGES "" CACHE STRING "capi;python;java;csharp;excel")
set(capi_benchmark)
if(DISCOUNTING_LANGUAGES)
  find_package(XBind REQUIRED)
  xbind_add_bindings(
    Discounting CONFIG "${CMAKE_CURRENT_SOURCE_DIR}/xbind.toml" LANGUAGES
    ${DISCOUNTING_LANGUAGES}
  )
  if("capi" IN_LIST DISCOUNTING_LANGUAGES)
    add_executable(DiscountingCapiBenchmark benchmarks/discounting_capi.cpp)
    target_link_libraries(
      DiscountingCapiBenchmark PRIVATE Discounting_capi XBench::XBench
    )
    set(capi_benchmark CAPI DiscountingCapiBenchmark)
  endif()
endif()

xbench_add_suite(
  discounting
  REFERENCE
  reference/discounting.json
  CPP
  DiscountingBenchmark
  ${capi_benchmark}
  BINDINGS
  Discounting
  PYTHON
  benchmarks/discounting_benchmark.py
  JAVA
  benchmarks/DiscountingBenchmark.java
  CSHARP
  benchmarks/DiscountingBenchmark.cs
  EXCEL
  benchmarks/discounting_excel.py
)
