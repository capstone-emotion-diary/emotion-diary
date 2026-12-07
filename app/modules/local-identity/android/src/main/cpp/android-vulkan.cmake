# Android provides the runtime loader, while shaders are compiled on the build host.
if(NOT ANDROID OR NOT ANDROID_ABI MATCHES "^(arm64-v8a|x86_64)$")
    message(FATAL_ERROR "The identity Vulkan backend requires an arm64-v8a or x86_64 Android NDK toolchain")
endif()

# Match the SDK revision used by b11879's Windows Vulkan build. The Android NDK
# provides Vulkan C headers, but its version and the presence of Vulkan-Hpp vary.
FetchContent_Declare(vulkan_headers
    URL https://codeload.github.com/KhronosGroup/Vulkan-Headers/tar.gz/e3b1eec08173d6b825cd3ac88c885a63b621504a
    URL_HASH SHA256=f492279345cbc10708b64fcd432b3ff6c8246a5837c4db2b649abba00cf82208
    DOWNLOAD_EXTRACT_TIMESTAMP TRUE)
FetchContent_Declare(SPIRV-Headers
    URL https://codeload.github.com/KhronosGroup/SPIRV-Headers/tar.gz/29981f65241605e08b0ede4cfeb999fe3b723c6a
    URL_HASH SHA256=232899f1ad4104fb5bc377b94596c7621575eee62ad9a9e8f929b63a7dd8a7ad
    DOWNLOAD_EXTRACT_TIMESTAMP TRUE
    OVERRIDE_FIND_PACKAGE)
FetchContent_MakeAvailable(vulkan_headers SPIRV-Headers)
set(Vulkan_INCLUDE_DIR "${vulkan_headers_SOURCE_DIR}/include" CACHE PATH "Khronos Vulkan-Hpp headers" FORCE)

find_library(identity_android_vulkan vulkan REQUIRED)
file(REAL_PATH "${CMAKE_ANDROID_NDK}" identity_ndk_real)
file(REAL_PATH "${identity_android_vulkan}" identity_loader_real)
cmake_path(IS_PREFIX identity_ndk_real "${identity_loader_real}" NORMALIZE identity_loader_is_target)
if(NOT identity_loader_is_target)
    message(FATAL_ERROR "Expected libvulkan.so in the selected Android NDK, found ${identity_android_vulkan}")
endif()
set(Vulkan_LIBRARY "${identity_android_vulkan}" CACHE FILEPATH "Android NDK Vulkan loader" FORCE)
find_program(Vulkan_GLSLC_EXECUTABLE NAMES glslc HINTS "$ENV{VULKAN_SDK}/bin" "$ENV{VULKAN_SDK}/Bin"
    NO_CMAKE_FIND_ROOT_PATH REQUIRED)
find_package(Vulkan REQUIRED COMPONENTS glslc)

# The shader generator is itself a native executable, built by a nested CMake
# invocation. Android's clang must not be used to link a desktop executable.
if(NOT GGML_VULKAN_SHADERS_GEN_TOOLCHAIN)
    if(CMAKE_HOST_WIN32)
        find_program(identity_host_cc NAMES cl NO_CMAKE_FIND_ROOT_PATH
            REQUIRED DOC "MSVC cl.exe from a Visual Studio x64 developer shell")
        set(identity_host_cxx "${identity_host_cc}")
    else()
        find_program(identity_host_cc NAMES gcc clang NO_CMAKE_FIND_ROOT_PATH REQUIRED)
        find_program(identity_host_cxx NAMES g++ clang++ NO_CMAKE_FIND_ROOT_PATH REQUIRED)
    endif()
    configure_file("${CMAKE_CURRENT_LIST_DIR}/shader-host-toolchain.cmake.in"
                   "${CMAKE_CURRENT_BINARY_DIR}/shader-host-toolchain.cmake" @ONLY)
    set(GGML_VULKAN_SHADERS_GEN_TOOLCHAIN "${CMAKE_CURRENT_BINARY_DIR}/shader-host-toolchain.cmake")
endif()

# Upstream's optional extension probes only distinguish a specific glslc error
# string. Detect crashes, unusable host binaries and incompatible target-env
# diagnostics explicitly, before the expensive shader build starts.
function(check_identity_shader_compiler probe_dir)
    file(GLOB probes "${probe_dir}/*.comp")
    if(NOT probes)
        message(FATAL_ERROR "Missing pinned Vulkan shader probes at ${probe_dir}")
    endif()
    foreach(probe IN LISTS probes)
        file(STRINGS "${probe}" directive REGEX "^#extension [A-Za-z0-9_]+ : require")
        string(REGEX MATCH "GL_[A-Za-z0-9_]+" extension "${directive}")
        execute_process(
            COMMAND "${Vulkan_GLSLC_EXECUTABLE}" --target-env=vulkan1.3 -fshader-stage=compute
                    "${probe}" -o "${CMAKE_CURRENT_BINARY_DIR}/identity-probe.spv"
            RESULT_VARIABLE result ERROR_VARIABLE error OUTPUT_QUIET)
        if(NOT result STREQUAL "0" AND NOT error MATCHES "extension not supported: ${extension}")
            message(FATAL_ERROR "Host glslc cannot compile ${probe}: ${error} (status ${result})")
        endif()
    endforeach()
endfunction()
