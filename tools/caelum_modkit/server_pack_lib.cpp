// Native part of the Modkit's server modpack builder (server_pack.py, pso_ep3_server_modpacks.md): sealing and opening
// with the same code as Caelum and Teaserv (caelum/shared/server_pack.hpp, Monocypher). Built by
// tools/build_modkit.ps1 (server_pack.dll) and tools/build_modkit.sh (libserver_pack.so); loaded with ctypes.
#include "../../caelum/shared/server_pack.hpp"

#ifdef _WIN32
#define SP_EXPORT extern "C" __declspec(dllexport)
#else
#define SP_EXPORT extern "C" __attribute__((visibility("default")))
#endif

namespace sp = caelum::serverpack;

// out receives size + 40 bytes (nonce | mac | ciphertext). Returns 0, or -1 on failure.
SP_EXPORT int sp_seal(const uint8_t* key, const uint8_t* pack_id, const char* label, size_t label_size,
                      const uint8_t* plain, size_t size, uint8_t* out) {
  try {
    sp::Key k;
    sp::PackId id;
    std::memcpy(k.data(), key, 32);
    std::memcpy(id.data(), pack_id, 16);
    const std::string blob = sp::seal(k, id, std::string(label, label_size), std::string(reinterpret_cast<const char*>(plain), size));
    crypto_wipe(k.data(), 32);
    std::memcpy(out, blob.data(), blob.size());
    return 0;
  } catch (...) {
    return -1;
  }
}

// out receives size - 40 bytes. Returns 0, or -1 when the blob does not match the key / pack / label.
SP_EXPORT int sp_open(const uint8_t* key, const uint8_t* pack_id, const char* label, size_t label_size,
                      const uint8_t* blob, size_t size, uint8_t* out) {
  try {
    sp::Key k;
    sp::PackId id;
    std::memcpy(k.data(), key, 32);
    std::memcpy(id.data(), pack_id, 16);
    const std::string plain = sp::open(k, id, std::string(label, label_size), blob, size);
    crypto_wipe(k.data(), 32);
    std::memcpy(out, plain.data(), plain.size());
    return 0;
  } catch (...) {
    return -1;
  }
}

// The public key of a server identity seed (for checks and tests; the Modkit never needs a server's seed).
SP_EXPORT void sp_identity_public(const uint8_t* seed, uint8_t* public_key) {
  sp::Key s;
  std::memcpy(s.data(), seed, 32);
  const auto identity = sp::Identity::from_seed(s);
  std::memcpy(public_key, identity.public_key.data(), 32);
}
