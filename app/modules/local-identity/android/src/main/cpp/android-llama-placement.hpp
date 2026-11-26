#pragma once

#include <jni.h>
#include <llama.h>
#include <ggml-backend.h>
#include <cstring>
#include <mutex>
#include <stdexcept>
#ifdef LOCAL_IDENTITY_VULKAN
#include <llama-ext.h>
#include <vulkan/vulkan.h>
#include <algorithm>
#include <vector>
#endif

namespace android_llama {
inline void initialize() {
    static std::once_flag initialized;
    std::call_once(initialized, [] {
        llama_log_set([](ggml_log_level, const char *, void *) {}, nullptr);
        llama_backend_init();
    });
}

#ifdef LOCAL_IDENTITY_VULKAN
// The pinned Vulkan backend labels every non-integrated adapter "GPU", even a
// software ICD. Its description is VkPhysicalDeviceProperties::deviceName.
inline std::vector<VkPhysicalDeviceProperties> vulkan_properties() {
    VkInstanceCreateInfo info{};
    info.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;
    VkInstance instance = VK_NULL_HANDLE;
    const auto status = vkCreateInstance(&info, nullptr, &instance);
    if (status == VK_ERROR_INCOMPATIBLE_DRIVER) return {};
    if (status != VK_SUCCESS) throw std::runtime_error("identity_vulkan_enumeration_failed");
    struct InstanceGuard {
        VkInstance instance;
        ~InstanceGuard() { vkDestroyInstance(instance, nullptr); }
    } guard{instance};
    uint32_t count = 0;
    if (vkEnumeratePhysicalDevices(instance, &count, nullptr) != VK_SUCCESS)
        throw std::runtime_error("identity_vulkan_enumeration_failed");
    if (count == 0) return {};
    std::vector<VkPhysicalDevice> devices(count);
    if (vkEnumeratePhysicalDevices(instance, &count, devices.data()) != VK_SUCCESS)
        throw std::runtime_error("identity_vulkan_enumeration_failed");
    std::vector<VkPhysicalDeviceProperties> result(count);
    for (uint32_t i = 0; i < count; ++i) vkGetPhysicalDeviceProperties(devices[i], &result[i]);
    return result;
}

inline ggml_backend_dev_t physical_vulkan_device() {
    const auto reg = ggml_backend_reg_by_name("Vulkan");
    if (!reg) return nullptr;
    std::vector<ggml_backend_dev_t> other;
    for (size_t i = 0; i < ggml_backend_reg_dev_count(reg); ++i) {
        const auto dev = ggml_backend_reg_dev_get(reg, i);
        const auto type = ggml_backend_dev_type(dev);
        // b11879 assigns IGPU only for VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU.
        if (type == GGML_BACKEND_DEVICE_TYPE_IGPU) return dev;
        if (type == GGML_BACKEND_DEVICE_TYPE_GPU) other.push_back(dev);
    }
    if (other.empty()) return nullptr;
    const auto properties = vulkan_properties();
    for (const auto dev : other) {
        const auto matches = [dev](const VkPhysicalDeviceProperties & p) {
            return std::strcmp(p.deviceName, ggml_backend_dev_description(dev)) == 0;
        };
        if (std::count_if(properties.begin(), properties.end(), matches) != 1) continue;
        if (std::find_if(properties.begin(), properties.end(), matches)->deviceType ==
                VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU) return dev;
    }
    return nullptr;
}
#endif

inline jobject placement(JNIEnv * env, const char * device, size_t gpu_bytes, const char * fallback) {
    const auto type = env->FindClass("expo/modules/localidentity/QwenPlacement");
    if (!type) return nullptr;
    const auto constructor = env->GetMethodID(type, "<init>", "([BJLjava/lang/String;)V");
    if (!constructor) return nullptr;
    // Vulkan deviceName is standard UTF-8, while NewStringUTF expects JNI modified UTF-8.
    const auto len = static_cast<jsize>(std::strlen(device));
    const auto name = env->NewByteArray(len);
    if (!name) return nullptr;
    env->SetByteArrayRegion(name, 0, len, reinterpret_cast<const jbyte *>(device));
    if (env->ExceptionCheck()) return nullptr;
    const auto reason = fallback ? env->NewStringUTF(fallback) : nullptr;
    if (env->ExceptionCheck()) return nullptr;
    return env->NewObject(type, constructor, name, static_cast<jlong>(gpu_bytes), reason);
}

// Each resident model owns its own null-terminated device list.
struct ModelDevice {
    ggml_backend_dev_t devices[2] = {};
    const char * fallback = nullptr;

    void select(llama_model_params & params) {
#ifdef LOCAL_IDENTITY_VULKAN
        devices[0] = physical_vulkan_device();
        fallback = devices[0] ? nullptr : "no_supported_physical_vulkan_gpu";
#else
        fallback = "vulkan_build_disabled";
#endif
        params.devices = devices;
        params.split_mode = LLAMA_SPLIT_MODE_NONE;
        params.main_gpu = 0;
        params.n_gpu_layers = devices[0] ? -1 : 0;
    }

    void configure(llama_context_params & params) const {
        params.offload_kqv = devices[0] != nullptr;
        params.op_offload = devices[0] != nullptr;
    }

    jobject report(JNIEnv * env, llama_context * context, const char * weights_error) const {
        size_t gpu_bytes = 0;
#ifdef LOCAL_IDENTITY_VULKAN
        if (devices[0]) {
            const auto buffers = llama_get_memory_breakdown(context);
            // Exclude CPU-mapped staging, compute scratch and KV cache.
            const auto weights = buffers.find(ggml_backend_dev_buffer_type(devices[0]));
            if (weights == buffers.end() || weights->second.model == 0)
                throw std::runtime_error(weights_error);
            gpu_bytes = weights->second.model;
        }
#endif
        const auto dev = devices[0] ? devices[0] : ggml_backend_dev_by_type(GGML_BACKEND_DEVICE_TYPE_CPU);
        const char * description = dev ? ggml_backend_dev_description(dev) : nullptr;
        if (!description || !*description) description = dev ? ggml_backend_dev_name(dev) : "CPU";
        return placement(env, description, gpu_bytes, fallback);
    }
};
} // namespace android_llama
