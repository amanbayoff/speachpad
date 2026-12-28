# The formatting engine: this program and the parts of llama.cpp it needs.
#   cmake -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DLLAMA=<folder with the sources of llama.cpp> formatter
cmake_minimum_required(VERSION 3.21)
project(speechpad-format C CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(LLAMA "" CACHE PATH "Sources of llama.cpp")
option(SPEECHPAD_VULKAN "Also build the part for video cards" ON)

# The processor part is built for several generations, the best one is chosen when the program starts.
set(BUILD_SHARED_LIBS ON CACHE BOOL "" FORCE)
set(GGML_BACKEND_DL ON CACHE BOOL "" FORCE)
set(GGML_NATIVE OFF CACHE BOOL "" FORCE)
set(GGML_CPU_ALL_VARIANTS ON CACHE BOOL "" FORCE)
set(GGML_OPENMP OFF CACHE BOOL "" FORCE)
set(GGML_VULKAN ${SPEECHPAD_VULKAN} CACHE BOOL "" FORCE)
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/bin)
set(CMAKE_LIBRARY_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/bin)
foreach(part COMMON TESTS TOOLS EXAMPLES SERVER APP)
    set(LLAMA_BUILD_${part} OFF CACHE BOOL "" FORCE)
endforeach()
add_subdirectory(${LLAMA} ${CMAKE_BINARY_DIR}/llama EXCLUDE_FROM_ALL)

add_executable(speechpad-format main.cpp)
target_include_directories(speechpad-format PRIVATE ${LLAMA}/vendor)
target_link_libraries(speechpad-format PRIVATE llama)
if(WIN32)
    target_compile_definitions(speechpad-format PRIVATE UNICODE _UNICODE NOMINMAX WIN32_LEAN_AND_MEAN)
    if(MINGW OR CMAKE_CXX_COMPILER_ID MATCHES "GNU")
        target_link_options(speechpad-format PRIVATE -municode)
    endif()
    if(MSVC)
        target_compile_options(speechpad-format PRIVATE /utf-8)
    endif()
endif()

# Everything the program needs, in one folder.
add_custom_target(package DEPENDS speechpad-format)
if(TARGET ggml-vulkan)
    add_dependencies(package ggml-vulkan)
    # It is loaded by this name and only when a video card is wanted.
    set_target_properties(ggml-vulkan PROPERTIES PREFIX "" OUTPUT_NAME "format-vulkan")
endif()
