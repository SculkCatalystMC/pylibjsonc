cmake_minimum_required(VERSION 3.18)
project(libjsonc-python LANGUAGES CXX)

option(LIBJSONC_PYTHON_ENABLE_CLANG_TIDY "Run clang-tidy during the build" OFF)

if(LIBJSONC_PYTHON_ENABLE_CLANG_TIDY)
    if(NOT CMAKE_GENERATOR MATCHES "Ninja|Makefiles")
        message(FATAL_ERROR "clang-tidy requires a Ninja or Makefiles generator; set CMAKE_GENERATOR=Ninja")
    endif()

    find_program(CLANG_TIDY_EXECUTABLE NAMES clang-tidy REQUIRED)
endif()

find_package(Python 3.12 REQUIRED COMPONENTS Interpreter Development.Module Development.SABIModule)
find_package(nanobind CONFIG REQUIRED)

include(FetchContent)
set(JSONC_BUILD_C_API OFF CACHE BOOL "Build the libjsonc C API")
set(JSONC_USE_TSL_ORDERED_MAP ON CACHE BOOL "Use tsl::ordered_map for ordered JSON objects")
FetchContent_Declare(
    libjsonc
    GIT_REPOSITORY https://github.com/SculkCatalystMC/libjsonc.git
    GIT_TAG v2.0.0
)
FetchContent_MakeAvailable(libjsonc)

nanobind_add_module(_native STABLE_ABI NOMINSIZE src/native.cpp)
target_compile_features(_native PRIVATE cxx_std_23)
target_link_libraries(_native PRIVATE libjsonc::libjsonc)

if(LIBJSONC_PYTHON_ENABLE_CLANG_TIDY)
    set_target_properties(_native PROPERTIES
        CXX_CLANG_TIDY "${CLANG_TIDY_EXECUTABLE};--config-file=${CMAKE_CURRENT_SOURCE_DIR}/.clang-tidy"
    )
endif()

if(MSVC)
    if(LIBJSONC_PYTHON_ENABLE_CLANG_TIDY)
        set_property(TARGET _native APPEND PROPERTY CXX_CLANG_TIDY "--extra-arg=/EHsc")
    endif()

    target_compile_options(_native PRIVATE /utf-8 /EHsc /W4
        $<$<OR:$<CONFIG:Release>,$<CONFIG:RelWithDebInfo>>:/O2>
    )
else()
    target_compile_options(_native PRIVATE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion
        $<$<OR:$<CONFIG:Release>,$<CONFIG:RelWithDebInfo>>:-O3>
    )
endif()

install(TARGETS _native LIBRARY DESTINATION libjsonc RUNTIME DESTINATION libjsonc)
