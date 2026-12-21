// SPDX-License-Identifier: GPL-3.0-only
// Route AUHAL playback back into capture on a private, hardware-free Pulse server.
#include <AudioToolbox/AudioUnit.h>
#include <CoreAudio/AudioHardware.h>
#include <pulse/pulseaudio.h>
#include <dispatch/dispatch.h>
#include <atomic>
#include <arpa/inet.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>

static bool privateServer(const char *expected)
{
    const char *server = getenv("PULSE_SERVER");
    if (!server || strcmp(server, expected) || strncmp(server, "unix:/tmp/dl-audio-",
        strlen("unix:/tmp/dl-audio-"))) return false;
    pa_mainloop *loop = pa_mainloop_new();
    if (!loop) { puts("no pa mainloop"); return false; }
    pa_context *context = pa_context_new(pa_mainloop_get_api(loop), "Darling virtual audio check");
    bool ok = false;
    if (context && pa_context_connect(context, nullptr, PA_CONTEXT_NOAUTOSPAWN, nullptr) == 0) {
        while (PA_CONTEXT_IS_GOOD(pa_context_get_state(context)) &&
               pa_context_get_state(context) != PA_CONTEXT_READY) {
            if (pa_mainloop_iterate(loop, 1, nullptr) < 0) break;
        }
        const char *actual = pa_context_get_server(context);
        ok = pa_context_get_state(context) == PA_CONTEXT_READY && actual && !strcmp(actual, expected);
        pa_context_disconnect(context);
    } else printf("Pulse connect failed %s (%d)\n", expected, context ? pa_context_errno(context) : -1);
    if (context) pa_context_unref(context);
    pa_mainloop_free(loop);
    return ok;
}

static AudioUnit stream;
static dispatch_semaphore_t done;
static std::atomic<unsigned> played{0}, captured{0}, good{0}, errors{0};
static float audio[100 * 320];
static std::atomic<unsigned> available{0};

// Keep network I/O off the audio callback. Publish complete packets only.
static bool receiveStream(int fd, int port, bool &started)
{
    sockaddr_in peer = {};
    peer.sin_family = AF_INET;
    peer.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    peer.sin_port = htons(port);
    if (connect(fd, reinterpret_cast<sockaddr *>(&peer), sizeof(peer)) ||
        send(fd, "stream", 6, 0) != 6) return false;
    for (unsigned seq = 0; seq < 100; ++seq) {
        if (seq == 16) continue; // Leave silence for the intentionally missing packet.
        unsigned char packet[642];
        pollfd wait = {fd, POLLIN, 0};
        if (poll(&wait, 1, 2000) != 1 || recv(fd, packet, sizeof(packet), 0) != 641 ||
            packet[0] != seq) return false;
        for (unsigned i = 0; i < 320; ++i) {
            int16_t sample = (packet[2*i+1] << 8) | packet[2*i+2];
            audio[seq*320+i] = sample / 32768.0f;
        }
        available.store((seq+1)*320);
        if (seq == 9) {
            if (AudioOutputUnitStart(stream)) return false;
            started = true;
        }
    }
    return true;
}

static OSStatus output(void *, AudioUnitRenderActionFlags *, const AudioTimeStamp *,
                       UInt32, UInt32 frames, AudioBufferList *list)
{
    if (!list || list->mNumberBuffers != 1 || !list->mBuffers[0].mData ||
        list->mBuffers[0].mDataByteSize < frames * 8) {
        ++errors;
        return -1;
    }
    auto *pcm = static_cast<float *>(list->mBuffers[0].mData);
    unsigned start = played.fetch_add(frames);
    unsigned limit = available.load();
    for (unsigned i = 0; i < frames; ++i) {
        pcm[i*2] = pcm[i*2+1] = start+i < limit ? audio[start+i] : 0;
    }
    return noErr;
}

static OSStatus input(void *, AudioUnitRenderActionFlags *, const AudioTimeStamp *time,
                      UInt32 bus, UInt32 frames, AudioBufferList *)
{
    float samples[4096 * 2] = {};
    AudioUnitRenderActionFlags flags = 0;
    AudioBufferList buffers = {1, {{2, frames * 8, samples}}};
    if (!frames || frames > 4096 || AudioUnitRender(stream, &flags, time, bus, frames, &buffers)
        || buffers.mBuffers[0].mDataByteSize != frames * 8) {
        ++errors;
        return -1;
    }
    captured += frames;
    // Count transitions with hysteresis to ignore resampling ripple and leading silence.
    unsigned edges = 0;
    int sign = 0;
    for (unsigned i = 0; i < frames; ++i) {
        float sample = samples[i*2];
        int next = sample > 0.01f ? 1 : sample < -0.01f ? -1 : 0;
        if (next && next != sign) {
            if (sign) ++edges;
            sign = next;
        }
    }
    if (edges > 1 && (edges-1)*44100 <= frames*2000 && (edges+2)*44100 >= frames*2000) {
        if ((good += frames) >= 11025) dispatch_semaphore_signal(done);
    }
    return noErr;
}

int main(int argc, char **argv)
{
    setvbuf(stdout, nullptr, _IONBF, 0);
    if (argc != 3 || !privateServer(argv[1])) {
        puts("FAIL no private audio server");
        return 1;
    }
    puts("Private audio connection verified");
    done = dispatch_semaphore_create(0);
    AudioComponentDescription desc = {kAudioUnitType_Output, kAudioUnitSubType_HALOutput,
                                      kAudioUnitManufacturer_Apple, 0, 0};
    AudioComponent component = AudioComponentFindNext(nullptr, &desc);
    if (!component || AudioComponentInstanceNew(component, &stream)) return 2;
    UInt32 on = 1, frames = 480;
    AudioStreamBasicDescription format = {32000, kAudioFormatLinearPCM,
        kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked, 8, 1, 8, 2, 32, 0};
    AURenderCallbackStruct play = {output, nullptr}, capture = {input, nullptr};
    if (AudioUnitSetProperty(stream, kAudioOutputUnitProperty_EnableIO, kAudioUnitScope_Input, 1,
                             &on, sizeof(on)) ||
        AudioUnitSetProperty(stream, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Input, 0,
                             &format, sizeof(format))) return 3;
    format.mSampleRate = 44100;
    if (AudioUnitSetProperty(stream, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Output, 1,
                             &format, sizeof(format)) ||
        AudioUnitSetProperty(stream, kAudioDevicePropertyBufferFrameSize, kAudioUnitScope_Global, 0,
                             &frames, sizeof(frames)) ||
        AudioUnitSetProperty(stream, kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input, 0,
                             &play, sizeof(play)) ||
        AudioUnitSetProperty(stream, kAudioOutputUnitProperty_SetInputCallback, kAudioUnitScope_Global, 0,
                             &capture, sizeof(capture)) || AudioUnitInitialize(stream)) return 4;
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    bool started = false;
    bool received = fd >= 0 && receiveStream(fd, atoi(argv[2]), started);
    if (fd >= 0) close(fd);
    if (received) puts("VOICE_STREAM_PASS");
    long timeout = !received || dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 3*NSEC_PER_SEC));
    OSStatus stopped = started ? AudioOutputUnitStop(stream) : -1;
    AudioUnitUninitialize(stream);
    AudioComponentInstanceDispose(stream);
    printf("played=%u captured=%u matched=%u errors=%u\n", played.load(), captured.load(),
           good.load(), errors.load());
    if (timeout || stopped || errors || played < 8000 || good < 11025) return 6;
    puts("LOOPBACK_PASS");
    return 0;
}
