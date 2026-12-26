# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

include_guard(GLOBAL)

get_filename_component(
  _XBENCH_HARNESS_DIR "${CMAKE_CURRENT_LIST_DIR}/../harness" ABSOLUTE
)
set(_XBENCH_HARNESS_DIR "${_XBENCH_HARNESS_DIR}" CACHE INTERNAL "")

# ~~~
# xbench_add_suite(<name> REFERENCE <json or folder>
#   [CPP <target>]           executable that uses xbench/xbench.h
#   [CAPI <target>]          the same, for a program that calls the C ABI
#   [BINDINGS <target>]      the library given to xbind_add_bindings()
#   [PYTHON <script>]        script that uses xbench.Runner
#   [JAVA <Main.java> ...]   the first file holds the main class
#   [CSHARP <Main.cs> ...]   the first file names the assembly
#   [EXCEL <script>]         python <script> <add-in> <folder of its DLLs>
#   [ARGS <option>...])      more options of `xbench run`
#
# Adds the ctest <name>.xbench, labelled benchmark, which runs `xbench run` on
# every language given. It runs alone, so that other tests do not disturb the
# timings. Call it after xbind_add_bindings(), in the same directory. A language
# whose binding this build does not have is left out, so one call serves every
# choice of languages.
# ~~~
function(xbench_add_suite name)
  cmake_parse_arguments(
    XBN "" "REFERENCE;CPP;CAPI;BINDINGS;PYTHON;EXCEL" "JAVA;CSHARP;ARGS"
    ${ARGN}
  )
  if(XBN_UNPARSED_ARGUMENTS OR NOT XBN_REFERENCE)
    message(
      FATAL_ERROR
        "xbench_add_suite(${name}): needs REFERENCE <json>; unknown arguments: "
        "'${XBN_UNPARSED_ARGUMENTS}'"
    )
  endif()
  if(CMAKE_VERSION VERSION_LESS 3.22)
    message(FATAL_ERROR "xbench_add_suite(${name}) needs CMake 3.22")
  endif()
  if((XBN_PYTHON
      OR XBN_JAVA
      OR XBN_CSHARP
      OR XBN_EXCEL
     )
     AND NOT XBN_BINDINGS
  )
    message(FATAL_ERROR "xbench_add_suite(${name}): needs BINDINGS <target>")
  endif()
  if(NOT Python3_EXECUTABLE)
    find_package(Python3 3.10 REQUIRED COMPONENTS Interpreter)
  endif()
  execute_process(
    COMMAND "${Python3_EXECUTABLE}" -c "import xbench.cli"
    RESULT_VARIABLE _missing OUTPUT_QUIET ERROR_QUIET
  )
  if(_missing)
    message(
      FATAL_ERROR
        "xbench_add_suite(${name}): ${Python3_EXECUTABLE} cannot import "
        "xbench; install it there, or set Python3_EXECUTABLE"
    )
  endif()

  # cpp is first: the first language that differs supplies the new value.
  set(_runners)
  set(_languages)
  set(_environment)
  foreach(_language IN ITEMS cpp capi)
    string(TOUPPER ${_language} _option)
    if(XBN_${_option})
      list(APPEND _languages ${_language})
      list(APPEND _runners --runner
           "${_language}=\"$<TARGET_FILE:${XBN_${_option}}>\""
      )
    endif()
  endforeach()

  if(XBN_PYTHON AND ${XBN_BINDINGS}_PYTHON_DIR)
    get_filename_component(_script "${XBN_PYTHON}" ABSOLUTE)
    list(APPEND _languages python)
    list(APPEND _runners --runner
         "python=\"${Python3_EXECUTABLE}\" \"${_script}\""
    )
    get_property(_dirs GLOBAL PROPERTY XBIND_PYTHON_DIRS)
    foreach(_dir IN LISTS _dirs)
      list(APPEND _environment "PYTHONPATH=path_list_prepend:${_dir}")
    endforeach()
  endif()
  if(XBN_JAVA AND ${XBN_BINDINGS}_JAR)
    _xbench_java(${name} ${XBN_BINDINGS} _runner ${XBN_JAVA})
    list(APPEND _languages java)
    list(APPEND _runners --runner "${_runner}")
  endif()
  if(XBN_CSHARP AND ${XBN_BINDINGS}_ASSEMBLY)
    _xbench_csharp(${name} ${XBN_BINDINGS} _runner ${XBN_CSHARP})
    list(APPEND _languages csharp)
    list(APPEND _runners --runner "${_runner}")
  endif()
  if(XBN_EXCEL AND ${XBN_BINDINGS}_XLL)
    get_filename_component(_script "${XBN_EXCEL}" ABSOLUTE)
    list(APPEND _languages excel)
    set(_runner "excel=\"${Python3_EXECUTABLE}\" \"${_script}\"")
    string(APPEND _runner " \"${${XBN_BINDINGS}_XLL}\"")
    string(APPEND _runner " \"$<TARGET_FILE_DIR:${XBN_BINDINGS}_excel>\"")
    list(APPEND _runners --runner "${_runner}")
    list(APPEND _environment
         "XBIND_MOCK_EXCEL_DIR=set:${_XBIND_PACKAGE_DIR}/testing"
    )
  endif()
  if(NOT _runners)
    message(
      WARNING "xbench_add_suite(${name}): this build has no language of it"
    )
    return()
  endif()

  get_filename_component(_reference "${XBN_REFERENCE}" ABSOLUTE)
  _xbench_flags(_flags)
  add_test(
    NAME ${name}.xbench
    COMMAND
      "${Python3_EXECUTABLE}" -m xbench run --color always --reference
      "${_reference}" ${_runners} --context "build_type=$<CONFIG>" --context
      "cxx_flags=${_flags}" ${XBN_ARGS}
  )
  set_tests_properties(
    ${name}.xbench PROPERTIES LABELS benchmark RUN_SERIAL ON
                              ENVIRONMENT_MODIFICATION "${_environment}"
  )
  list(JOIN _languages ", " _text)
  message("  Benchmark suite     : ${name}.xbench (${_text})")
endfunction()

# The flags of every C++ target in the configuration that is tested. The ones
# with a path are left out: they say more about the machine than the speed.
function(_xbench_flags out_var)
  set(_flags "${CMAKE_CXX_FLAGS}")
  foreach(_config IN LISTS CMAKE_BUILD_TYPE CMAKE_CONFIGURATION_TYPES)
    string(TOUPPER "${_config}" _upper)
    string(APPEND _flags
           "$<$<CONFIG:${_config}>: ${CMAKE_CXX_FLAGS_${_upper}}>"
    )
  endforeach()
  string(REGEX REPLACE "(^| )[^ >]+[/\\][^ >]*" "" _flags "${_flags}")
  set(${out_var} "${_flags}" PARENT_SCOPE)
endfunction()

# Compiles the Java harness and the sources with the build.
function(_xbench_java name bindings out_var)
  find_package(Java 21 REQUIRED COMPONENTS Runtime Development)
  set(_sources "${_XBENCH_HARNESS_DIR}/java/xbench/Runner.java")
  foreach(_source IN LISTS ARGN)
    get_filename_component(_source "${_source}" ABSOLUTE)
    list(APPEND _sources "${_source}")
  endforeach()
  list(GET _sources 1 _main)
  get_filename_component(_main "${_main}" NAME_WE)
  set(_javac_args)
  set(_java_args "--enable-native-access=ALL-UNNAMED")
  if(Java_VERSION_MAJOR EQUAL 21) # java.lang.foreign is a preview in 21
    set(_javac_args --release 21 --enable-preview)
    string(APPEND _java_args " --enable-preview")
  endif()
  get_property(_jars GLOBAL PROPERTY XBIND_${bindings}_CLASSPATH)
  set(_classes "${CMAKE_CURRENT_BINARY_DIR}/xbench/${name}/java")
  set(_separator ":")
  if(CMAKE_HOST_WIN32)
    set(_separator "$<SEMICOLON>")
  endif()
  # An argument file, because the class path may be long. The jars' paths may
  # hold $<CONFIG>.
  set(_classpath "${_classes}-$<CONFIG>.txt")
  list(JOIN _jars "${_separator}" _joined)
  file(GENERATE OUTPUT "${_classpath}"
       CONTENT "-cp\n\"${_joined}${_separator}${_classes}\"\n"
  )
  add_custom_command(
    OUTPUT "${_classes}/stamp.txt"
    COMMAND "${CMAKE_COMMAND}" -E rm -rf "${_classes}"
    COMMAND "${Java_JAVAC_EXECUTABLE}" ${_javac_args} -encoding UTF-8
            "@${_classpath}" -d "${_classes}" ${_sources}
    COMMAND "${CMAKE_COMMAND}" -E touch "${_classes}/stamp.txt"
    DEPENDS ${_sources} ${_jars} ${bindings}_java "${_classpath}"
    COMMENT "XBench: compiling the Java benchmarks of ${name}"
    VERBATIM
  )
  add_custom_target(${name}_xbench_java ALL DEPENDS "${_classes}/stamp.txt")
  set(_runner "java=\"${Java_JAVA_EXECUTABLE}\" ${_java_args}")
  string(APPEND _runner " \"@${_classpath}\" ${_main}")
  set(${out_var} "${_runner}" PARENT_SCOPE)
endfunction()

# Compiles the C# harness and the sources with the build, beside the assemblies
# and native libraries of the binding, where the runtime finds them.
function(_xbench_csharp name bindings out_var)
  set(_sources "${_XBENCH_HARNESS_DIR}/csharp/Runner.cs")
  foreach(_source IN LISTS ARGN)
    get_filename_component(_source "${_source}" ABSOLUTE)
    list(APPEND _sources "${_source}")
  endforeach()
  list(GET _sources 1 _main)
  get_filename_component(_main "${_main}" NAME_WE)
  get_property(_assemblies GLOBAL PROPERTY XBIND_${bindings}_ASSEMBLIES)
  get_property(_dirs GLOBAL PROPERTY XBIND_${bindings}_CSHARP_DIRS)
  set(_root "${CMAKE_CURRENT_BINARY_DIR}/xbench/${name}/csharp")
  set(_out "${_root}/$<CONFIG>")
  set(_text)
  foreach(_dll IN LISTS _assemblies)
    string(APPEND _text "-r:\"${_dll}\"\n")
  endforeach()
  set(_references "${_root}-references-$<CONFIG>.rsp")
  file(GENERATE OUTPUT "${_references}" CONTENT "${_text}")
  # Without tiered compilation, methods are fully optimized before the timing
  # starts.
  set(_json "{\"runtimeOptions\":{\"tfm\":\"${XBIND_CSHARP_TFM}\",")
  string(APPEND _json "\"rollForward\":\"LatestMajor\",\"framework\":{")
  string(APPEND _json "\"name\":\"Microsoft.NETCore.App\",")
  string(APPEND _json "\"version\":\"8.0.0\"},\"configProperties\":{")
  string(APPEND _json "\"System.Runtime.TieredCompilation\":false}}}\n")
  file(GENERATE OUTPUT "${_out}/${_main}.runtimeconfig.json" CONTENT "${_json}")
  set(_copy)
  foreach(_dir IN LISTS _dirs)
    list(
      APPEND
      _copy
      COMMAND
      "${CMAKE_COMMAND}"
      -E
      copy_directory
      "${_dir}"
      "${_out}"
    )
  endforeach()
  add_custom_command(
    OUTPUT "${_root}/stamp.txt"
    COMMAND "${CMAKE_COMMAND}" -E make_directory "${_out}" ${_copy}
    COMMAND
      ${XBIND_CSC} -nologo -noconfig -nostdlib -optimize+ -nullable:enable
      -langversion:latest "@${XBIND_CSHARP_REFS}" "@${_references}" -target:exe
      "-out:${_out}/${_main}.dll" ${_sources}
    COMMAND "${CMAKE_COMMAND}" -E touch "${_root}/stamp.txt"
    DEPENDS ${_sources} ${_assemblies} ${bindings}_csharp "${_references}"
    COMMENT "XBench: compiling the C# benchmarks of ${name}"
    VERBATIM
  )
  add_custom_target(${name}_xbench_csharp ALL DEPENDS "${_root}/stamp.txt")
  set(${out_var} "csharp=\"${XBIND_DOTNET}\" \"${_out}/${_main}.dll\""
      PARENT_SCOPE
  )
endfunction()
