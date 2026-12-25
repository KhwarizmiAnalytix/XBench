# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

# XBench CMake package: find_package(XBench REQUIRED) with XBench_DIR set to the
# output of `xbench cmake-dir`. It gives the target XBench::XBench, the header
# of the C++ harness, and xbench_add_suite().

if(NOT TARGET XBench::XBench)
  add_library(XBench::XBench INTERFACE IMPORTED GLOBAL)
  set_target_properties(
    XBench::XBench
    PROPERTIES INTERFACE_INCLUDE_DIRECTORIES
               "${CMAKE_CURRENT_LIST_DIR}/../harness/cpp"
               INTERFACE_COMPILE_FEATURES cxx_std_20
  )
endif()
include("${CMAKE_CURRENT_LIST_DIR}/XBench.cmake")
set(XBench_FOUND TRUE)
