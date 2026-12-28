#ifndef EHR_RECEIVER_PROFILE_H
#define EHR_RECEIVER_PROFILE_H
#include <stdint.h>

/* Private entry points, in Thumb mode. Keep paired with tools/native_patch.py.
 * The installer verifies exact input and output fingerprints; these exported
 * offsets are a second runtime check, not a replacement for that allowlist. */
struct ehr_receiver_profile {
    uintptr_t derive, cleanup, idle;
};
static inline int ehr_receiver_profile(uintptr_t create, uintptr_t setup,
                                       struct ehr_receiver_profile *profile) {
    if (create == 0x14515 && setup == 0x10ed1) {
        *profile = (struct ehr_receiver_profile){0xf015, 0x14481, 0xd8e1};
        return 1;
    }
    if (create == 0x1459d && setup == 0x10f59) {
        *profile = (struct ehr_receiver_profile){0xf095, 0x14509, 0xd961};
        return 1;
    }
    return 0;
}
#endif
