#ifndef HOMEROUTES_DECODER_H
#define HOMEROUTES_DECODER_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
#define HR_EXPORT __attribute__((visibility("default")))
typedef struct HrDecoder HrDecoder;
enum HrColorMode {
    HR_601_LIMITED, HR_601_FULL, HR_709_LIMITED, HR_709_FULL
};
typedef struct {
    uint8_t *plane[3];
    int width, height, stride[2];
    enum HrColorMode color;
} HrPicture;
/* All calls on one instance must be serialized. Picture storage lasts until next call. */
/* Expected even I420 output dimensions, bounded to the advertised 832x720 screen. */
HR_EXPORT HrDecoder *hr_decoder_create(int width, int height);
/* One complete Annex-B access unit, including SPS/PPS before the first IDR.
 * Returns 1 for a picture, 0 for buffering/parameter sets, negative on error.
 * NULL/0 drains delayed pictures at end of stream only. */
HR_EXPORT int hr_decoder_decode(HrDecoder *, const uint8_t *, int, HrPicture *);
HR_EXPORT void hr_decoder_destroy(HrDecoder *);
int hr_picture_rgba(const HrPicture *, uint8_t *rgba, int stride);
#ifdef __cplusplus
}
#endif
#endif
