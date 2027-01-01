/* Minimal C declaration wrappers for the Android port when built with musl. */
#ifndef G16_ADBD_CDEFS_H
#define G16_ADBD_CDEFS_H
#if defined(__GLIBC__)
#include_next <sys/cdefs.h>
#endif
#ifndef __BEGIN_DECLS
#ifdef __cplusplus
#define __BEGIN_DECLS extern "C" {
#define __END_DECLS }
#else
#define __BEGIN_DECLS
#define __END_DECLS
#endif
#endif
#endif
