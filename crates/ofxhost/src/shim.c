/* The calls OpenFX declares with a variable number of arguments, which Rust cannot
   define: a parameter's values got and set, and a plugin's messages. Each reads its
   arguments by the parameter's shape and hands them to the host (host.rs). */

#include <stdarg.h>
#include <stdio.h>

#include "ofxCore.h"
#include "ofxParam.h"

/* A parameter's shape: what its values are (0 whole numbers, 1 numbers, 2 text, 3 none)
   and how many. Nonzero: no such parameter. */
extern int eb_param_shape(void *param, int *kind, int *count);
extern int eb_param_get(void *param, int *ints, double *doubles, const char **text);
extern int eb_param_set(void *param, const int *ints, const double *doubles, const char *text);
extern int eb_message(void *handle, const char *type, const char *id, const char *text, int persistent);

static OfxStatus get(void *param, va_list ap, double scale) {
    int kind = 3, count = 0, ints[4] = {0};
    double doubles[4] = {0};
    const char *text = "";
    if (eb_param_shape(param, &kind, &count))
        return kOfxStatErrBadHandle;
    if (eb_param_get(param, ints, doubles, &text))
        return kOfxStatErrBadHandle;
    if (kind == 0) {
        for (int i = 0; i < count; i++)
            *va_arg(ap, int *) = (int)(ints[i] * scale);
    } else if (kind == 1) {
        for (int i = 0; i < count; i++)
            *va_arg(ap, double *) = doubles[i] * scale;
    } else if (kind == 2) {
        *va_arg(ap, char **) = (char *)text;
    } else {
        return kOfxStatErrUnsupported;
    }
    return kOfxStatOK;
}

static OfxStatus set(void *param, va_list ap) {
    int kind = 3, count = 0, ints[4] = {0};
    double doubles[4] = {0};
    const char *text = 0;
    if (eb_param_shape(param, &kind, &count))
        return kOfxStatErrBadHandle;
    if (kind == 0) {
        for (int i = 0; i < count; i++)
            ints[i] = va_arg(ap, int);
    } else if (kind == 1) {
        for (int i = 0; i < count; i++)
            doubles[i] = va_arg(ap, double);
    } else if (kind == 2) {
        text = va_arg(ap, const char *);
    } else {
        return kOfxStatErrUnsupported;
    }
    return eb_param_set(param, ints, doubles, text) ? kOfxStatErrBadHandle : kOfxStatOK;
}

OfxStatus eb_paramGetValue(OfxParamHandle param, ...) {
    va_list ap;
    va_start(ap, param);
    OfxStatus st = get(param, ap, 1.0);
    va_end(ap);
    return st;
}

/* The host holds one value a parameter, the one for the frame being made: the engine
   works out a keyframed setting's value and sends it with each frame. */
OfxStatus eb_paramGetValueAtTime(OfxParamHandle param, OfxTime time, ...) {
    (void)time;
    va_list ap;
    va_start(ap, time);
    OfxStatus st = get(param, ap, 1.0);
    va_end(ap);
    return st;
}

/* Nothing changes over time here: no slope. */
OfxStatus eb_paramGetDerivative(OfxParamHandle param, OfxTime time, ...) {
    (void)time;
    va_list ap;
    va_start(ap, time);
    OfxStatus st = get(param, ap, 0.0);
    va_end(ap);
    return st;
}

OfxStatus eb_paramGetIntegral(OfxParamHandle param, OfxTime time1, OfxTime time2, ...) {
    va_list ap;
    va_start(ap, time2);
    OfxStatus st = get(param, ap, time2 - time1);
    va_end(ap);
    return st;
}

OfxStatus eb_paramSetValue(OfxParamHandle param, ...) {
    va_list ap;
    va_start(ap, param);
    OfxStatus st = set(param, ap);
    va_end(ap);
    return st;
}

OfxStatus eb_paramSetValueAtTime(OfxParamHandle param, OfxTime time, ...) {
    (void)time;
    va_list ap;
    va_start(ap, time);
    OfxStatus st = set(param, ap);
    va_end(ap);
    return st;
}

static OfxStatus say(void *handle, const char *type, const char *id, const char *format, va_list ap, int persistent) {
    char text[2048];
    text[0] = 0;
    if (format)
        vsnprintf(text, sizeof text, format, ap);
    return eb_message(handle, type ? type : "", id ? id : "", text, persistent);
}

OfxStatus eb_message_v(void *handle, const char *type, const char *id, const char *format, ...) {
    va_list ap;
    va_start(ap, format);
    OfxStatus st = say(handle, type, id, format, ap, 0);
    va_end(ap);
    return st;
}

OfxStatus eb_persistent_message_v(void *handle, const char *type, const char *id, const char *format, ...) {
    va_list ap;
    va_start(ap, format);
    OfxStatus st = say(handle, type, id, format, ap, 1);
    va_end(ap);
    return st;
}
