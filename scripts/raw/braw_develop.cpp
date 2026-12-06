// editbrain's Blackmagic RAW helper: a clip developed by Blackmagic's own RAW SDK, which
// editbrain does not ship. scripts/raw_setup.sh builds this against the SDK installed on
// the machine (its headers and BlackmagicRawAPIDispatch.cpp), and ingest runs it.
//
//   braw-develop --sdk DIR --info CLIP        one line of JSON: size, rate, frames, timecode
//   braw-develop --sdk DIR CLIP [--from N] [--count M] [--gamma NAME] [--gamut NAME]
//                                             the frames on standard output, in order, each
//                                             16-bit R'G'B' (FFmpeg's rgb48le), full range
//   braw-develop --sdk DIR CLIP --trim OUT [--from N] [--count M]
//                                             those frames as a Blackmagic RAW clip of
//                                             their own, untouched (a short excerpt)
//
// DIR holds libBlackmagicRawAPI.so. Developed as shot (white balance, ISO), in color
// science generation 5, to Blackmagic Design Film in the Blackmagic Design wide gamut
// unless told otherwise, with no LUT and no gamut compression: the picture a log file
// from the camera would hold. Exit status 0 when every frame asked for was written.

#include "BlackmagicRawAPI.h"

#include <atomic>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <mutex>
#include <string>
#include <vector>

namespace {

std::mutex g_lock;
std::condition_variable g_changed;
std::map<uint64_t, std::vector<uint8_t>> g_done;  // developed, waiting their turn to be written
int g_in_flight = 0;
bool g_failed = false;
std::string g_why;

void fail(const std::string& why) {
    std::lock_guard<std::mutex> hold(g_lock);
    if (!g_failed) {
        g_failed = true;
        g_why = why;
    }
    g_changed.notify_all();
}

class Callback : public IBlackmagicRawCallback {
public:
    IBlackmagicRawClipProcessingAttributes* attributes = nullptr;

    void ReadComplete(IBlackmagicRawJob* job, HRESULT result, IBlackmagicRawFrame* frame) override {
        void* index = nullptr;
        job->GetUserData(&index);
        IBlackmagicRawJob* develop = nullptr;
        if (SUCCEEDED(result)) result = frame->SetResourceFormat(blackmagicRawResourceFormatRGBU16);
        if (SUCCEEDED(result)) result = frame->CreateJobDecodeAndProcessFrame(attributes, nullptr, &develop);
        if (SUCCEEDED(result)) result = develop->SetUserData(index);
        if (SUCCEEDED(result)) result = develop->Submit();
        if (FAILED(result)) fail("a frame could not be read");
        // A job is its maker's to release, once submitted: never from its own callback.
        if (develop) develop->Release();
    }

    void ProcessComplete(IBlackmagicRawJob* job, HRESULT result, IBlackmagicRawProcessedImage* image) override {
        void* index = nullptr;
        job->GetUserData(&index);
        uint32_t bytes = 0;
        void* data = nullptr;
        if (SUCCEEDED(result)) result = image->GetResourceSizeBytes(&bytes);
        if (SUCCEEDED(result)) result = image->GetResource(&data);
        if (FAILED(result) || data == nullptr) {
            fail("a frame could not be developed");
        } else {
            const uint8_t* p = static_cast<const uint8_t*>(data);
            std::lock_guard<std::mutex> hold(g_lock);
            g_done.emplace(reinterpret_cast<uintptr_t>(index), std::vector<uint8_t>(p, p + bytes));
            g_changed.notify_all();
        }
    }

    void ReadAudioComplete(IBlackmagicRawJob*, HRESULT, IBlackmagicRawAudioBuffer*) override {}
    void DecodeComplete(IBlackmagicRawJob*, HRESULT) override {}
    void TrimProgress(IBlackmagicRawJob*, float) override {}
    void TrimComplete(IBlackmagicRawJob*, HRESULT result) override {
        if (FAILED(result)) fail("the excerpt could not be written");
        {
            std::lock_guard<std::mutex> hold(g_lock);
            g_in_flight = -1;
        }
        g_changed.notify_all();
    }
    void SidecarMetadataParseWarning(IBlackmagicRawClip*, const char*, uint32_t, const char*) override {}
    void SidecarMetadataParseError(IBlackmagicRawClip*, const char*, uint32_t, const char*) override {}
    void PreparePipelineComplete(void*, HRESULT) override {}

    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID, LPVOID*) override { return E_NOINTERFACE; }
    ULONG STDMETHODCALLTYPE AddRef() override { return 1; }
    ULONG STDMETHODCALLTYPE Release() override { return 1; }
};

bool set_text(IBlackmagicRawClipProcessingAttributes* a, BlackmagicRawClipProcessingAttribute what, const char* text) {
    Variant v;
    VariantInit(&v);
    v.vt = blackmagicRawVariantTypeString;
    v.bstrVal = text;
    return SUCCEEDED(a->SetClipAttribute(what, &v));
}

bool set_u16(IBlackmagicRawClipProcessingAttributes* a, BlackmagicRawClipProcessingAttribute what, uint16_t n) {
    Variant v;
    VariantInit(&v);
    v.vt = blackmagicRawVariantTypeU16;
    v.uiVal = n;
    return SUCCEEDED(a->SetClipAttribute(what, &v));
}

std::string quoted(const char* s) {
    std::string out = "\"";
    for (; s && *s; ++s) {
        if (*s == '"' || *s == '\\') out += '\\';
        if (static_cast<unsigned char>(*s) >= 0x20) out += *s;
    }
    return out + "\"";
}

int die(const std::string& why) {
    std::fprintf(stderr, "braw-develop: %s\n", why.c_str());
    return 1;
}

}  // namespace

int main(int argc, const char* argv[]) {
    std::string sdk = "/usr/lib64/blackmagic/BlackmagicRAWSDK/Linux/Libraries", clip_path, trim, gamma = "Blackmagic Design Film", gamut = "Blackmagic Design";
    bool info = false;
    uint64_t from = 0, count = UINT64_MAX;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        auto next = [&]() -> const char* { return i + 1 < argc ? argv[++i] : ""; };
        if (a == "--sdk") sdk = next();
        else if (a == "--info") info = true;
        else if (a == "--from") from = std::strtoull(next(), nullptr, 10);
        else if (a == "--count") count = std::strtoull(next(), nullptr, 10);
        else if (a == "--trim") trim = next();
        else if (a == "--gamma") gamma = next();
        else if (a == "--gamut") gamut = next();
        else clip_path = a;
    }
    if (clip_path.empty()) return die("which clip?");

    IBlackmagicRawFactory* factory = CreateBlackmagicRawFactoryInstanceFromPath(sdk.c_str());
    if (!factory) return die("Blackmagic's RAW library is not in " + sdk);
    IBlackmagicRaw* codec = nullptr;
    if (FAILED(factory->CreateCodec(&codec))) return die("the RAW library gave no codec");
    IBlackmagicRawClip* clip = nullptr;
    if (FAILED(codec->OpenClip(clip_path.c_str(), &clip))) return die("not a Blackmagic RAW clip it can open: " + clip_path);

    uint32_t width = 0, height = 0;
    float rate = 0;
    uint64_t frames = 0;
    const char* timecode = "";
    const char* camera = "";
    clip->GetWidth(&width);
    clip->GetHeight(&height);
    clip->GetFrameRate(&rate);
    clip->GetFrameCount(&frames);
    clip->GetTimecodeForFrame(0, &timecode);
    clip->GetCameraType(&camera);
    if (info) {
        std::printf("{\"width\": %u, \"height\": %u, \"rate\": %.6f, \"frames\": %llu, \"timecode\": %s, \"camera\": %s}\n", width, height, rate,
                    static_cast<unsigned long long>(frames), quoted(timecode).c_str(), quoted(camera).c_str());
        return 0;
    }

    IBlackmagicRawClipProcessingAttributes* attributes = nullptr;
    if (FAILED(clip->CloneClipProcessingAttributes(&attributes))) return die("the clip's processing settings could not be read");
    // Generation 5 first: the gammas and gamuts a generation offers differ.
    set_u16(attributes, blackmagicRawClipProcessingAttributeColorScienceGen, 5);
    if (!set_text(attributes, blackmagicRawClipProcessingAttributeGamut, gamut.c_str())) return die("the clip has no gamut \"" + gamut + "\"");
    if (!set_text(attributes, blackmagicRawClipProcessingAttributeGamma, gamma.c_str())) return die("the clip has no gamma \"" + gamma + "\"");
    set_text(attributes, blackmagicRawClipProcessingAttributePost3DLUTMode, "Disabled");
    set_u16(attributes, blackmagicRawClipProcessingAttributeGamutCompressionEnable, 0);

    Callback callback;
    callback.attributes = attributes;
    if (FAILED(codec->SetCallback(&callback))) return die("the codec took no callback");

    const uint64_t end = count > frames - std::min(from, frames) ? frames : from + count;
    if (!trim.empty()) {
        IBlackmagicRawJob* job = nullptr;
        if (from >= end || FAILED(clip->CreateJobTrim(trim.c_str(), from, end - from, nullptr, nullptr, &job)) || FAILED(job->Submit())) return die("the excerpt could not be started");
        job->Release();
        std::unique_lock<std::mutex> hold(g_lock);
        g_changed.wait(hold, [] { return g_in_flight < 0 || g_failed; });
        hold.unlock();
        codec->FlushJobs();
        return g_failed ? die(g_why) : 0;
    }
    const size_t frame_bytes = static_cast<size_t>(width) * height * 6;
    uint64_t submitted = from, written = from;
    const int ahead = 6;  // frames read or developed and not yet written
    while (written < end) {
        std::vector<uint8_t> out;
        {
            std::unique_lock<std::mutex> hold(g_lock);
            if (g_failed) break;
            auto it = g_done.find(written);
            if (it != g_done.end()) {
                out = std::move(it->second);
                g_done.erase(it);
                --g_in_flight;
            } else if (submitted < end && g_in_flight < ahead) {
                ++g_in_flight;
                hold.unlock();
                IBlackmagicRawJob* job = nullptr;
                HRESULT r = clip->CreateJobReadFrame(submitted, &job);
                if (SUCCEEDED(r)) r = job->SetUserData(reinterpret_cast<void*>(static_cast<uintptr_t>(submitted)));
                if (SUCCEEDED(r)) r = job->Submit();
                if (job) job->Release();
                if (FAILED(r)) fail("a frame could not be asked for");
                ++submitted;
                continue;
            } else {
                g_changed.wait(hold);
                continue;
            }
        }
        if (out.size() != frame_bytes) {
            fail("a developed frame is not the clip's size");
            break;
        }
        if (std::fwrite(out.data(), 1, out.size(), stdout) != out.size()) {
            fail("nothing is taking the frames");
            break;
        }
        ++written;
    }
    codec->FlushJobs();
    std::fflush(stdout);
    if (g_failed) return die(g_why + " (frame " + std::to_string(written) + ")");
    return 0;
}
