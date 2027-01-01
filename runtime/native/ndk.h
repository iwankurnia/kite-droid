// Android's native media interfaces for apps in C and C++ (docs/media.md): the types of the NDK's headers,
// declared by hand (there are no NDK headers here), and what the functions behind the exported names are
// called. The exported names themselves are made by tools/ndk_calls.py from runtime/native/ndk_calls.txt.
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "bionic.h"
#include "graphics.h"

typedef long ssize_t;
typedef long off_t;
typedef long long off64_t;

// media/NdkMediaError.h
typedef int media_status_t;
enum {
    AMEDIA_OK = 0,
    AMEDIACODEC_ERROR_INSUFFICIENT_RESOURCE = 1100,
    AMEDIACODEC_ERROR_RECLAIMED = 1101,
    AMEDIA_ERROR_UNKNOWN = 1,
    AMEDIA_ERROR_MALFORMED = -1007,
    AMEDIA_ERROR_UNSUPPORTED = -1010,
    AMEDIA_ERROR_INVALID_OBJECT = -10004,
    AMEDIA_ERROR_INVALID_PARAMETER = -10005,
    AMEDIA_ERROR_INVALID_OPERATION = -10006,
    AMEDIA_ERROR_IO = -1004,
    AMEDIA_ERROR_WOULD_BLOCK = -10011,
};

typedef struct AMediaFormat AMediaFormat;
typedef struct AMediaExtractor AMediaExtractor;
typedef struct AMediaCodec AMediaCodec;
typedef struct AMediaCodecCryptoInfo AMediaCodecCryptoInfo;
typedef struct AMediaCrypto AMediaCrypto;
typedef struct AMediaDataSource AMediaDataSource;
typedef struct AMediaPsshInfo AMediaPsshInfo;
typedef struct window ANativeWindow;

// media/NdkMediaExtractor.h
typedef enum {
    AMEDIAEXTRACTOR_SEEK_PREVIOUS_SYNC = 0,
    AMEDIAEXTRACTOR_SEEK_NEXT_SYNC = 1,
    AMEDIAEXTRACTOR_SEEK_CLOSEST_SYNC = 2,
} AMediaExtractorSeekTo;
enum {
    AMEDIAEXTRACTOR_SAMPLE_FLAG_SYNC = 1,
    AMEDIAEXTRACTOR_SAMPLE_FLAG_ENCRYPTED = 2,
    AMEDIAEXTRACTOR_SAMPLE_FLAG_PARTIAL_FRAME = 4,
};

// media/NdkMediaCodec.h
typedef struct AMediaCodecBufferInfo {
    int32_t offset;
    int32_t size;
    int64_t presentationTimeUs;
    uint32_t flags;
} AMediaCodecBufferInfo;

enum {
    AMEDIACODEC_INFO_OUTPUT_BUFFERS_CHANGED = -3,
    AMEDIACODEC_INFO_OUTPUT_FORMAT_CHANGED = -2,
    AMEDIACODEC_INFO_TRY_AGAIN_LATER = -1,
};
enum {
    AMEDIACODEC_BUFFER_FLAG_CODEC_CONFIG = 2,
    AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM = 4,
    AMEDIACODEC_BUFFER_FLAG_PARTIAL_FRAME = 8,
};
enum { AMEDIACODEC_CONFIGURE_FLAG_ENCODE = 1 };

typedef void (*AMediaCodecOnAsyncInputAvailable)(AMediaCodec *codec, void *userdata, int32_t index);
typedef void (*AMediaCodecOnAsyncOutputAvailable)(AMediaCodec *codec, void *userdata, int32_t index,
                                                  AMediaCodecBufferInfo *bufferInfo);
typedef void (*AMediaCodecOnAsyncFormatChanged)(AMediaCodec *codec, void *userdata, AMediaFormat *format);
typedef void (*AMediaCodecOnAsyncError)(AMediaCodec *codec, void *userdata, media_status_t error,
                                        const char *detail);
typedef struct AMediaCodecOnAsyncNotifyCallback {
    AMediaCodecOnAsyncInputAvailable onAsyncInputAvailable;
    AMediaCodecOnAsyncOutputAvailable onAsyncOutputAvailable;
    AMediaCodecOnAsyncFormatChanged onAsyncFormatChanged;
    AMediaCodecOnAsyncError onAsyncError;
} AMediaCodecOnAsyncNotifyCallback;
typedef void (*AMediaCodecOnFrameRenderedCallback)(AMediaCodec *codec, void *userdata, int64_t mediaTimeUs,
                                                   int64_t nanoTimeNs);

// --- ndk_media.c: what the exported names call ---

// AMediaFormat: named values of the kinds Android's formats hold.
AMediaFormat *kd_format_new(void);
void kd_format_delete(AMediaFormat *format);
AMediaFormat *kd_format_copy(AMediaFormat *format);
void kd_format_clear(AMediaFormat *format);
bool kd_format_get_int32(AMediaFormat *format, const char *name, int32_t *out);
bool kd_format_get_int64(AMediaFormat *format, const char *name, int64_t *out);
bool kd_format_get_float(AMediaFormat *format, const char *name, float *out);
bool kd_format_get_double(AMediaFormat *format, const char *name, double *out);
bool kd_format_get_string(AMediaFormat *format, const char *name, const char **out);
bool kd_format_get_buffer(AMediaFormat *format, const char *name, void **data, size_t *size);
bool kd_format_get_rect(AMediaFormat *format, const char *name, int32_t *left, int32_t *top, int32_t *right,
                        int32_t *bottom);
bool kd_format_get_size(AMediaFormat *format, const char *name, size_t *out);
void kd_format_set_int32(AMediaFormat *format, const char *name, int32_t value);
void kd_format_set_int64(AMediaFormat *format, const char *name, int64_t value);
void kd_format_set_float(AMediaFormat *format, const char *name, float value);
void kd_format_set_double(AMediaFormat *format, const char *name, double value);
void kd_format_set_string(AMediaFormat *format, const char *name, const char *value);
void kd_format_set_buffer(AMediaFormat *format, const char *name, const void *data, size_t size);
void kd_format_set_rect(AMediaFormat *format, const char *name, int32_t left, int32_t top, int32_t right,
                        int32_t bottom);
void kd_format_set_size(AMediaFormat *format, const char *name, size_t size);
char *kd_format_to_string(AMediaFormat *format);

// AMediaExtractor: the desktop's reader (bridge/media/demux.c).
AMediaExtractor *kd_extractor_new(void);
void kd_extractor_delete(AMediaExtractor *extractor);
media_status_t kd_extractor_set_data_source(AMediaExtractor *extractor, const char *path);
media_status_t kd_extractor_set_data_source_fd(AMediaExtractor *extractor, int fd, off64_t offset,
                                               off64_t length);
media_status_t kd_extractor_set_data_source_custom(AMediaExtractor *extractor, AMediaDataSource *src);
size_t kd_extractor_get_track_count(AMediaExtractor *extractor);
AMediaFormat *kd_extractor_get_track_format(AMediaExtractor *extractor, size_t idx);
media_status_t kd_extractor_select_track(AMediaExtractor *extractor, size_t idx);
media_status_t kd_extractor_unselect_track(AMediaExtractor *extractor, size_t idx);
media_status_t kd_extractor_seek_to(AMediaExtractor *extractor, int64_t timeUs, AMediaExtractorSeekTo mode);
bool kd_extractor_advance(AMediaExtractor *extractor);
ssize_t kd_extractor_read_sample_data(AMediaExtractor *extractor, uint8_t *buffer, size_t capacity);
int kd_extractor_get_sample_track_index(AMediaExtractor *extractor);
int64_t kd_extractor_get_sample_time(AMediaExtractor *extractor);
size_t kd_extractor_get_sample_size(AMediaExtractor *extractor);
uint32_t kd_extractor_get_sample_flags(AMediaExtractor *extractor);
media_status_t kd_extractor_get_sample_format(AMediaExtractor *extractor, AMediaFormat *format);
AMediaFormat *kd_extractor_get_file_format(AMediaExtractor *extractor);
int64_t kd_extractor_get_cached_duration(AMediaExtractor *extractor);
media_status_t kd_extractor_get_pssh_info(AMediaExtractor *extractor, AMediaPsshInfo *info);
media_status_t kd_extractor_get_sample_crypto_info(AMediaExtractor *extractor, AMediaCodecCryptoInfo **info);

// AMediaCodec: the desktop's decoders (bridge/media/decode.c).
AMediaCodec *kd_codec_create_decoder(const char *mime);
AMediaCodec *kd_codec_create_decoder_for_client(const char *mime,
                                                AMediaCodecOnFrameRenderedCallback onFrameRendered,
                                                void *userdata);
AMediaCodec *kd_codec_create_by_name(const char *name);
AMediaCodec *kd_codec_create_by_name_for_client(const char *name,
                                                AMediaCodecOnFrameRenderedCallback onFrameRendered,
                                                void *userdata);
AMediaCodec *kd_codec_create_encoder(const char *mime);
AMediaCodec *kd_codec_create_encoder_for_client(const char *mime,
                                                AMediaCodecOnFrameRenderedCallback onFrameRendered,
                                                void *userdata);
media_status_t kd_codec_configure(AMediaCodec *codec, const AMediaFormat *format, ANativeWindow *surface,
                                  AMediaCrypto *crypto, uint32_t flags);
media_status_t kd_codec_start(AMediaCodec *codec);
media_status_t kd_codec_stop(AMediaCodec *codec);
media_status_t kd_codec_flush(AMediaCodec *codec);
void kd_codec_delete(AMediaCodec *codec);
uint8_t *kd_codec_get_input_buffer(AMediaCodec *codec, size_t idx, size_t *out_size);
uint8_t *kd_codec_get_output_buffer(AMediaCodec *codec, size_t idx, size_t *out_size);
ssize_t kd_codec_dequeue_input_buffer(AMediaCodec *codec, int64_t timeoutUs);
media_status_t kd_codec_queue_input_buffer(AMediaCodec *codec, size_t idx, off_t offset, size_t size,
                                           uint64_t time, uint32_t flags);
media_status_t kd_codec_queue_secure_input_buffer(AMediaCodec *codec, size_t idx, off_t offset,
                                                  AMediaCodecCryptoInfo *crypto, uint64_t time,
                                                  uint32_t flags);
ssize_t kd_codec_dequeue_output_buffer(AMediaCodec *codec, AMediaCodecBufferInfo *info, int64_t timeoutUs);
AMediaFormat *kd_codec_get_output_format(AMediaCodec *codec);
AMediaFormat *kd_codec_get_input_format(AMediaCodec *codec);
AMediaFormat *kd_codec_get_buffer_format(AMediaCodec *codec, size_t idx);
media_status_t kd_codec_release_output_buffer(AMediaCodec *codec, size_t idx, bool render);
media_status_t kd_codec_release_output_buffer_at_time(AMediaCodec *codec, size_t idx, int64_t timestampNs);
media_status_t kd_codec_set_output_surface(AMediaCodec *codec, ANativeWindow *surface);
media_status_t kd_codec_set_parameters(AMediaCodec *codec, const AMediaFormat *params);
media_status_t kd_codec_get_name(AMediaCodec *codec, char **out_name);
void kd_codec_release_name(AMediaCodec *codec, char *name);
media_status_t kd_codec_set_async_notify(AMediaCodec *codec, AMediaCodecOnAsyncNotifyCallback callback,
                                         void *userdata);
media_status_t kd_codec_set_on_frame_rendered(AMediaCodec *codec,
                                              AMediaCodecOnFrameRenderedCallback callback, void *userdata);
media_status_t kd_codec_create_input_surface(AMediaCodec *codec, ANativeWindow **surface);
media_status_t kd_codec_create_persistent_input_surface(ANativeWindow **surface);
media_status_t kd_codec_set_input_surface(AMediaCodec *codec, ANativeWindow *surface);
media_status_t kd_codec_signal_end_of_input(AMediaCodec *codec);
void kd_codec_release_crypto(AMediaCodec *codec);
bool kd_action_is_recoverable(int32_t code);
bool kd_action_is_transient(int32_t code);

// The NDK's names, as tools/ndk_calls.py exports them (runtime/native/ndk_calls.txt).
AMediaFormat *AMediaFormat_new(void);
void AMediaFormat_delete(AMediaFormat *format);
AMediaFormat *AMediaFormat_copy(AMediaFormat *format);
void AMediaFormat_clear(AMediaFormat *format);
bool AMediaFormat_getInt32(AMediaFormat *format, const char *name, int32_t *out);
bool AMediaFormat_getInt64(AMediaFormat *format, const char *name, int64_t *out);
bool AMediaFormat_getFloat(AMediaFormat *format, const char *name, float *out);
bool AMediaFormat_getDouble(AMediaFormat *format, const char *name, double *out);
bool AMediaFormat_getString(AMediaFormat *format, const char *name, const char **out);
bool AMediaFormat_getBuffer(AMediaFormat *format, const char *name, void **data, size_t *size);
bool AMediaFormat_getRect(AMediaFormat *format, const char *name, int32_t *left, int32_t *top,
                          int32_t *right, int32_t *bottom);
bool AMediaFormat_getSize(AMediaFormat *format, const char *name, size_t *out);
void AMediaFormat_setInt32(AMediaFormat *format, const char *name, int32_t value);
void AMediaFormat_setInt64(AMediaFormat *format, const char *name, int64_t value);
void AMediaFormat_setFloat(AMediaFormat *format, const char *name, float value);
void AMediaFormat_setDouble(AMediaFormat *format, const char *name, double value);
void AMediaFormat_setString(AMediaFormat *format, const char *name, const char *value);
void AMediaFormat_setBuffer(AMediaFormat *format, const char *name, const void *data, size_t size);
void AMediaFormat_setRect(AMediaFormat *format, const char *name, int32_t left, int32_t top, int32_t right,
                          int32_t bottom);
void AMediaFormat_setSize(AMediaFormat *format, const char *name, size_t size);
char *AMediaFormat_toString(AMediaFormat *format);

AMediaExtractor *AMediaExtractor_new(void);
void AMediaExtractor_delete(AMediaExtractor *extractor);
media_status_t AMediaExtractor_setDataSource(AMediaExtractor *extractor, const char *path);
media_status_t AMediaExtractor_setDataSourceFd(AMediaExtractor *extractor, int fd, off64_t offset,
                                               off64_t length);
media_status_t AMediaExtractor_setDataSourceCustom(AMediaExtractor *extractor, AMediaDataSource *src);
size_t AMediaExtractor_getTrackCount(AMediaExtractor *extractor);
AMediaFormat *AMediaExtractor_getTrackFormat(AMediaExtractor *extractor, size_t idx);
media_status_t AMediaExtractor_selectTrack(AMediaExtractor *extractor, size_t idx);
media_status_t AMediaExtractor_unselectTrack(AMediaExtractor *extractor, size_t idx);
media_status_t AMediaExtractor_seekTo(AMediaExtractor *extractor, int64_t timeUs, AMediaExtractorSeekTo mode);
bool AMediaExtractor_advance(AMediaExtractor *extractor);
ssize_t AMediaExtractor_readSampleData(AMediaExtractor *extractor, uint8_t *buffer, size_t capacity);
int AMediaExtractor_getSampleTrackIndex(AMediaExtractor *extractor);
int64_t AMediaExtractor_getSampleTime(AMediaExtractor *extractor);
size_t AMediaExtractor_getSampleSize(AMediaExtractor *extractor);
uint32_t AMediaExtractor_getSampleFlags(AMediaExtractor *extractor);
media_status_t AMediaExtractor_getSampleFormat(AMediaExtractor *extractor, AMediaFormat *format);
AMediaFormat *AMediaExtractor_getFileFormat(AMediaExtractor *extractor);
int64_t AMediaExtractor_getCachedDuration(AMediaExtractor *extractor);
media_status_t AMediaExtractor_getPsshInfo(AMediaExtractor *extractor, AMediaPsshInfo *info);
media_status_t AMediaExtractor_getSampleCryptoInfo(AMediaExtractor *extractor, AMediaCodecCryptoInfo **info);

AMediaCodec *AMediaCodec_createDecoderByType(const char *mime);
AMediaCodec *AMediaCodec_createDecoderByTypeForClient(const char *mime,
                                                      AMediaCodecOnFrameRenderedCallback onFrameRendered,
                                                      void *userdata);
AMediaCodec *AMediaCodec_createCodecByName(const char *name);
AMediaCodec *AMediaCodec_createCodecByNameForClient(const char *name,
                                                    AMediaCodecOnFrameRenderedCallback onFrameRendered,
                                                    void *userdata);
AMediaCodec *AMediaCodec_createEncoderByType(const char *mime);
AMediaCodec *AMediaCodec_createEncoderByTypeForClient(const char *mime,
                                                      AMediaCodecOnFrameRenderedCallback onFrameRendered,
                                                      void *userdata);
media_status_t AMediaCodec_configure(AMediaCodec *codec, const AMediaFormat *format, ANativeWindow *surface,
                                     AMediaCrypto *crypto, uint32_t flags);
media_status_t AMediaCodec_start(AMediaCodec *codec);
media_status_t AMediaCodec_stop(AMediaCodec *codec);
media_status_t AMediaCodec_flush(AMediaCodec *codec);
void AMediaCodec_delete(AMediaCodec *codec);
uint8_t *AMediaCodec_getInputBuffer(AMediaCodec *codec, size_t idx, size_t *out_size);
uint8_t *AMediaCodec_getOutputBuffer(AMediaCodec *codec, size_t idx, size_t *out_size);
ssize_t AMediaCodec_dequeueInputBuffer(AMediaCodec *codec, int64_t timeoutUs);
media_status_t AMediaCodec_queueInputBuffer(AMediaCodec *codec, size_t idx, off_t offset, size_t size,
                                            uint64_t time, uint32_t flags);
media_status_t AMediaCodec_queueSecureInputBuffer(AMediaCodec *codec, size_t idx, off_t offset,
                                                  AMediaCodecCryptoInfo *crypto, uint64_t time,
                                                  uint32_t flags);
ssize_t AMediaCodec_dequeueOutputBuffer(AMediaCodec *codec, AMediaCodecBufferInfo *info, int64_t timeoutUs);
AMediaFormat *AMediaCodec_getOutputFormat(AMediaCodec *codec);
AMediaFormat *AMediaCodec_getInputFormat(AMediaCodec *codec);
AMediaFormat *AMediaCodec_getBufferFormat(AMediaCodec *codec, size_t idx);
media_status_t AMediaCodec_releaseOutputBuffer(AMediaCodec *codec, size_t idx, bool render);
media_status_t AMediaCodec_releaseOutputBufferAtTime(AMediaCodec *codec, size_t idx, int64_t timestampNs);
media_status_t AMediaCodec_setOutputSurface(AMediaCodec *codec, ANativeWindow *surface);
media_status_t AMediaCodec_setParameters(AMediaCodec *codec, const AMediaFormat *params);
media_status_t AMediaCodec_getName(AMediaCodec *codec, char **out_name);
void AMediaCodec_releaseName(AMediaCodec *codec, char *name);
media_status_t AMediaCodec_setAsyncNotifyCallback(AMediaCodec *codec,
                                                  AMediaCodecOnAsyncNotifyCallback callback, void *userdata);
media_status_t AMediaCodec_setOnFrameRenderedCallback(AMediaCodec *codec,
                                                      AMediaCodecOnFrameRenderedCallback callback,
                                                      void *userdata);
media_status_t AMediaCodec_createInputSurface(AMediaCodec *codec, ANativeWindow **surface);
media_status_t AMediaCodec_createPersistentInputSurface(ANativeWindow **surface);
media_status_t AMediaCodec_setInputSurface(AMediaCodec *codec, ANativeWindow *surface);
media_status_t AMediaCodec_signalEndOfInputStream(AMediaCodec *codec);
void AMediaCodec_releaseCrypto(AMediaCodec *codec);
bool AMediaCodecActionCode_isRecoverable(int32_t code);
bool AMediaCodecActionCode_isTransient(int32_t code);
