/* The host's test plugin: a filter with one setting of each common kind. Its picture
   is the source's, mirrored left to right if Mode says so, inverted if Invert is on,
   times Gain and Tint; alpha as it came. With Mark on, a square of 8 pixels around Spot
   (a place in the picture, its default the middle given as a fraction of the frame) is
   inverted. With the note "same" it says every frame is its source untouched, and would
   render black if asked all the same. It reads its settings and its pictures the way
   plugins do, through the suites the host gives. */

#include <stdio.h>
#include <string.h>

#include "ofxImageEffect.h"
#include "ofxMemory.h"
#include "ofxMessage.h"
#include "ofxMultiThread.h"

static OfxHost *host;
static OfxPropertySuiteV1 *props;
static OfxImageEffectSuiteV1 *effects;
static OfxParameterSuiteV1 *params;
static OfxMessageSuiteV1 *messages;
static OfxMultiThreadSuiteV1 *threads;

static void set_host(OfxHost *h) { host = h; }

static OfxStatus load(void) {
    if (!host)
        return kOfxStatErrMissingHostFeature;
    /* A log beside itself, as some plugins write: wherever the host runs it. */
    FILE *log = fopen("eb_test.log", "w");
    if (log) {
        fputs("loaded\n", log);
        fclose(log);
    }
    props = (OfxPropertySuiteV1 *)host->fetchSuite(host->host, kOfxPropertySuite, 1);
    effects = (OfxImageEffectSuiteV1 *)host->fetchSuite(host->host, kOfxImageEffectSuite, 1);
    params = (OfxParameterSuiteV1 *)host->fetchSuite(host->host, kOfxParameterSuite, 1);
    messages = (OfxMessageSuiteV1 *)host->fetchSuite(host->host, kOfxMessageSuite, 1);
    threads = (OfxMultiThreadSuiteV1 *)host->fetchSuite(host->host, kOfxMultiThreadSuite, 1);
    return props && effects && params && messages && threads ? kOfxStatOK : kOfxStatErrMissingHostFeature;
}

static OfxStatus describe(OfxImageEffectHandle effect) {
    OfxPropertySetHandle p;
    effects->getPropertySet(effect, &p);
    props->propSetString(p, kOfxPropLabel, 0, "Editbrain Test");
    props->propSetString(p, kOfxImageEffectPluginPropGrouping, 0, "Test");
    props->propSetString(p, kOfxImageEffectPropSupportedContexts, 0, kOfxImageEffectContextFilter);
    props->propSetString(p, kOfxImageEffectPropSupportedPixelDepths, 0, kOfxBitDepthFloat);
    props->propSetInt(p, kOfxImageEffectPropSupportsTiles, 0, 0);
    return kOfxStatOK;
}

static OfxStatus describe_in_context(OfxImageEffectHandle effect) {
    OfxPropertySetHandle p;
    effects->clipDefine(effect, kOfxImageEffectSimpleSourceClipName, &p);
    props->propSetString(p, kOfxImageEffectPropSupportedComponents, 0, kOfxImageComponentRGBA);
    effects->clipDefine(effect, kOfxImageEffectOutputClipName, &p);
    props->propSetString(p, kOfxImageEffectPropSupportedComponents, 0, kOfxImageComponentRGBA);

    OfxParamSetHandle set;
    effects->getParamSet(effect, &set);
    params->paramDefine(set, kOfxParamTypeDouble, "gain", &p);
    props->propSetString(p, kOfxPropLabel, 0, "Gain");
    props->propSetString(p, kOfxParamPropHint, 0, "Every color times this");
    props->propSetDouble(p, kOfxParamPropDefault, 0, 1.0);
    props->propSetDouble(p, kOfxParamPropMin, 0, 0.0);
    props->propSetDouble(p, kOfxParamPropMax, 0, 4.0);
    props->propSetDouble(p, kOfxParamPropDisplayMin, 0, 0.0);
    props->propSetDouble(p, kOfxParamPropDisplayMax, 0, 2.0);
    params->paramDefine(set, kOfxParamTypeBoolean, "invert", &p);
    props->propSetString(p, kOfxPropLabel, 0, "Invert");
    props->propSetInt(p, kOfxParamPropDefault, 0, 0);
    params->paramDefine(set, kOfxParamTypeRGB, "tint", &p);
    props->propSetString(p, kOfxPropLabel, 0, "Tint");
    props->propSetDouble(p, kOfxParamPropDefault, 0, 1.0);
    props->propSetDouble(p, kOfxParamPropDefault, 1, 1.0);
    props->propSetDouble(p, kOfxParamPropDefault, 2, 1.0);
    params->paramDefine(set, kOfxParamTypeChoice, "mode", &p);
    props->propSetString(p, kOfxPropLabel, 0, "Mode");
    props->propSetString(p, kOfxParamPropChoiceOption, 0, "As it is");
    props->propSetString(p, kOfxParamPropChoiceOption, 1, "Mirrored");
    props->propSetInt(p, kOfxParamPropDefault, 0, 0);
    params->paramDefine(set, kOfxParamTypeString, "note", &p);
    props->propSetString(p, kOfxPropLabel, 0, "Note");
    props->propSetString(p, kOfxParamPropDefault, 0, "none");
    params->paramDefine(set, kOfxParamTypeInteger2D, "shift", &p);
    props->propSetString(p, kOfxPropLabel, 0, "Shift");
    props->propSetInt(p, kOfxParamPropDefault, 0, 0);
    props->propSetInt(p, kOfxParamPropDefault, 1, 0);
    params->paramDefine(set, kOfxParamTypeBoolean, "mark", &p);
    props->propSetString(p, kOfxPropLabel, 0, "Mark");
    props->propSetInt(p, kOfxParamPropDefault, 0, 0);
    params->paramDefine(set, kOfxParamTypeDouble2D, "spot", &p);
    props->propSetString(p, kOfxPropLabel, 0, "Spot");
    props->propSetString(p, kOfxParamPropDoubleType, 0, kOfxParamDoubleTypeXYAbsolute);
    props->propSetString(p, kOfxParamPropDefaultCoordinateSystem, 0, kOfxParamCoordinatesNormalised);
    props->propSetDouble(p, kOfxParamPropDefault, 0, 0.5);
    props->propSetDouble(p, kOfxParamPropDefault, 1, 0.5);
    /* A place given as a fraction only where the host is seen to take fractions, as
       plugins made with the support library ask: the property is read first, and a
       host without it gets pixels the plugin works out for itself. */
    params->paramDefine(set, kOfxParamTypeDouble2D, "corner", &p);
    props->propSetString(p, kOfxPropLabel, 0, "Corner");
    props->propSetString(p, kOfxParamPropDoubleType, 0, kOfxParamDoubleTypeXYAbsolute);
    char *system = NULL;
    if (props->propGetString(p, kOfxParamPropDefaultCoordinateSystem, 0, &system) == kOfxStatOK) {
        props->propSetString(p, kOfxParamPropDefaultCoordinateSystem, 0, kOfxParamCoordinatesNormalised);
        props->propSetDouble(p, kOfxParamPropDefault, 0, 0.25);
        props->propSetDouble(p, kOfxParamPropDefault, 1, 0.25);
    } else {
        props->propSetDouble(p, kOfxParamPropDefault, 0, 9.0);
        props->propSetDouble(p, kOfxParamPropDefault, 1, 9.0);
    }
    return kOfxStatOK;
}

/* The note, as the instance has it. */
static const char *note_of(OfxImageEffectHandle effect) {
    OfxParamSetHandle set;
    effects->getParamSet(effect, &set);
    OfxParamHandle p;
    char *note = 0;
    params->paramGetHandle(set, "note", &p, 0);
    params->paramGetValue(p, &note);
    return note ? note : "";
}

static OfxStatus is_identity(OfxImageEffectHandle effect, OfxPropertySetHandle out) {
    if (strcmp(note_of(effect), "same"))
        return kOfxStatReplyDefault;
    props->propSetString(out, kOfxPropName, 0, kOfxImageEffectSimpleSourceClipName);
    return kOfxStatOK;
}

struct Job {
    const float *src;
    float *dst;
    int src_row, dst_row, width, height;
    int x1, y1;       /* the output's bounds' corner */
    int sx1, sy1, sx2, sy2; /* the source's bounds */
    double gain, tint[3];
    int invert, mirror;
    int mark;
    double spot[2];
};

static void rows(unsigned int index, unsigned int count, void *arg) {
    struct Job *j = (struct Job *)arg;
    for (int y = (int)index; y < j->height; y += (int)count) {
        float *out = (float *)((char *)j->dst + (ptrdiff_t)y * j->dst_row);
        int sy = y + j->y1;
        for (int x = 0; x < j->width; x++) {
            int sx = j->mirror ? j->sx2 - 1 - (x + j->x1 - j->sx1) : x + j->x1;
            float px[4] = {0, 0, 0, 0};
            if (sx >= j->sx1 && sx < j->sx2 && sy >= j->sy1 && sy < j->sy2)
                memcpy(px, (const char *)j->src + (ptrdiff_t)(sy - j->sy1) * j->src_row + (size_t)(sx - j->sx1) * 16, 16);
            int marked = j->mark && x + j->x1 >= j->spot[0] - 4 && x + j->x1 < j->spot[0] + 4 && sy >= j->spot[1] - 4 && sy < j->spot[1] + 4;
            for (int c = 0; c < 3; c++) {
                double v = j->invert != marked ? 1.0 - px[c] : px[c];
                out[x * 4 + c] = (float)(v * j->gain * j->tint[c]);
            }
            out[x * 4 + 3] = px[3];
        }
    }
}

static OfxStatus render(OfxImageEffectHandle effect, OfxPropertySetHandle in) {
    OfxTime time;
    props->propGetDouble(in, kOfxPropTime, 0, &time);
    OfxRectI window;
    props->propGetIntN(in, kOfxImageEffectPropRenderWindow, 4, &window.x1);

    OfxImageClipHandle source, output;
    effects->clipGetHandle(effect, kOfxImageEffectSimpleSourceClipName, &source, 0);
    effects->clipGetHandle(effect, kOfxImageEffectOutputClipName, &output, 0);
    OfxPropertySetHandle src = 0, dst = 0;
    if (effects->clipGetImage(source, time, 0, &src) != kOfxStatOK || effects->clipGetImage(output, time, 0, &dst) != kOfxStatOK) {
        if (src)
            effects->clipReleaseImage(src);
        messages->message(effect, kOfxMessageError, "no-picture", "no picture at %g", time);
        return kOfxStatFailed;
    }
    struct Job j;
    void *data;
    OfxRectI sb, db;
    props->propGetPointer(src, kOfxImagePropData, 0, &data);
    j.src = (const float *)data;
    props->propGetInt(src, kOfxImagePropRowBytes, 0, &j.src_row);
    props->propGetIntN(src, kOfxImagePropBounds, 4, &sb.x1);
    props->propGetPointer(dst, kOfxImagePropData, 0, &data);
    props->propGetInt(dst, kOfxImagePropRowBytes, 0, &j.dst_row);
    props->propGetIntN(dst, kOfxImagePropBounds, 4, &db.x1);
    /* The window's corner of the output. */
    j.dst = (float *)((char *)data + (ptrdiff_t)(window.y1 - db.y1) * j.dst_row + (size_t)(window.x1 - db.x1) * 16);
    j.width = window.x2 - window.x1;
    j.height = window.y2 - window.y1;
    j.x1 = window.x1;
    j.y1 = window.y1;
    j.sx1 = sb.x1, j.sy1 = sb.y1, j.sx2 = sb.x2, j.sy2 = sb.y2;

    OfxParamSetHandle set;
    effects->getParamSet(effect, &set);
    OfxParamHandle p;
    params->paramGetHandle(set, "gain", &p, 0);
    params->paramGetValueAtTime(p, time, &j.gain);
    params->paramGetHandle(set, "invert", &p, 0);
    params->paramGetValue(p, &j.invert);
    params->paramGetHandle(set, "tint", &p, 0);
    params->paramGetValueAtTime(p, time, &j.tint[0], &j.tint[1], &j.tint[2]);
    params->paramGetHandle(set, "mode", &p, 0);
    params->paramGetValue(p, &j.mirror);
    char *note = 0;
    params->paramGetHandle(set, "note", &p, 0);
    params->paramGetValue(p, &note);
    if (note && !strcmp(note, "fail")) {
        messages->message(effect, kOfxMessageError, "asked", "asked to fail");
        effects->clipReleaseImage(src);
        effects->clipReleaseImage(dst);
        return kOfxStatFailed;
    }
    int shift[2] = {0, 0};
    params->paramGetHandle(set, "shift", &p, 0);
    params->paramGetValue(p, &shift[0], &shift[1]);
    j.x1 -= shift[0];
    j.y1 -= shift[1];
    params->paramGetHandle(set, "mark", &p, 0);
    params->paramGetValue(p, &j.mark);
    params->paramGetHandle(set, "spot", &p, 0);
    params->paramGetValueAtTime(p, time, &j.spot[0], &j.spot[1]);
    if (note && !strcmp(note, "same"))
        j.gain = 0.0;

    unsigned int cpus = 1;
    threads->multiThreadNumCPUs(&cpus);
    if (cpus > 4)
        cpus = 4;
    threads->multiThread(rows, cpus, &j);
    effects->clipReleaseImage(src);
    effects->clipReleaseImage(dst);
    return kOfxStatOK;
}

static OfxStatus entry(const char *action, const void *handle, OfxPropertySetHandle in, OfxPropertySetHandle out) {
    OfxImageEffectHandle effect = (OfxImageEffectHandle)handle;
    if (!strcmp(action, kOfxActionLoad))
        return load();
    if (!strcmp(action, kOfxActionDescribe))
        return describe(effect);
    if (!strcmp(action, kOfxImageEffectActionDescribeInContext))
        return describe_in_context(effect);
    if (!strcmp(action, kOfxImageEffectActionIsIdentity))
        return is_identity(effect, out);
    if (!strcmp(action, kOfxImageEffectActionRender))
        return render(effect, in);
    return kOfxStatReplyDefault;
}

/* A second plugin: two pictures in, mixed. Its second picture ("B") must be there. */

static OfxStatus mix_describe(OfxImageEffectHandle effect) {
    OfxPropertySetHandle p;
    effects->getPropertySet(effect, &p);
    props->propSetString(p, kOfxPropLabel, 0, "Editbrain Test Mix");
    props->propSetString(p, kOfxImageEffectPluginPropGrouping, 0, "Test");
    props->propSetString(p, kOfxImageEffectPropSupportedContexts, 0, kOfxImageEffectContextGeneral);
    props->propSetString(p, kOfxImageEffectPropSupportedPixelDepths, 0, kOfxBitDepthFloat);
    props->propSetInt(p, kOfxImageEffectPropSupportsTiles, 0, 0);
    return kOfxStatOK;
}

static OfxStatus mix_describe_in_context(OfxImageEffectHandle effect) {
    OfxPropertySetHandle p;
    effects->clipDefine(effect, kOfxImageEffectSimpleSourceClipName, &p);
    props->propSetString(p, kOfxImageEffectPropSupportedComponents, 0, kOfxImageComponentRGBA);
    effects->clipDefine(effect, "B", &p);
    props->propSetString(p, kOfxImageEffectPropSupportedComponents, 0, kOfxImageComponentRGBA);
    effects->clipDefine(effect, kOfxImageEffectOutputClipName, &p);
    props->propSetString(p, kOfxImageEffectPropSupportedComponents, 0, kOfxImageComponentRGBA);
    OfxParamSetHandle set;
    effects->getParamSet(effect, &set);
    params->paramDefine(set, kOfxParamTypeDouble, "mix", &p);
    props->propSetString(p, kOfxPropLabel, 0, "Mix");
    props->propSetDouble(p, kOfxParamPropDefault, 0, 0.5);
    props->propSetDouble(p, kOfxParamPropMin, 0, 0.0);
    props->propSetDouble(p, kOfxParamPropMax, 0, 1.0);
    return kOfxStatOK;
}

static double mix_of(OfxImageEffectHandle effect, OfxTime time) {
    OfxParamSetHandle set;
    OfxParamHandle p;
    double mix = 0.5;
    effects->getParamSet(effect, &set);
    params->paramGetHandle(set, "mix", &p, 0);
    params->paramGetValueAtTime(p, time, &mix);
    return mix;
}

static OfxStatus mix_is_identity(OfxImageEffectHandle effect, OfxPropertySetHandle in, OfxPropertySetHandle out) {
    OfxTime time = 0;
    props->propGetDouble(in, kOfxPropTime, 0, &time);
    double mix = mix_of(effect, time);
    if (mix > 0.0 && mix < 1.0)
        return kOfxStatReplyDefault;
    props->propSetString(out, kOfxPropName, 0, mix <= 0.0 ? kOfxImageEffectSimpleSourceClipName : "B");
    return kOfxStatOK;
}

static OfxStatus mix_render(OfxImageEffectHandle effect, OfxPropertySetHandle in) {
    OfxTime time;
    props->propGetDouble(in, kOfxPropTime, 0, &time);
    OfxImageClipHandle a, b, output;
    effects->clipGetHandle(effect, kOfxImageEffectSimpleSourceClipName, &a, 0);
    effects->clipGetHandle(effect, "B", &b, 0);
    effects->clipGetHandle(effect, kOfxImageEffectOutputClipName, &output, 0);
    OfxPropertySetHandle pa = 0, pb = 0, po = 0;
    if (effects->clipGetImage(a, time, 0, &pa) != kOfxStatOK || effects->clipGetImage(b, time, 0, &pb) != kOfxStatOK || effects->clipGetImage(output, time, 0, &po) != kOfxStatOK) {
        if (pa)
            effects->clipReleaseImage(pa);
        if (pb)
            effects->clipReleaseImage(pb);
        messages->message(effect, kOfxMessageError, "no-picture", "a picture is missing at %g", time);
        return kOfxStatFailed;
    }
    void *da, *db, *dout;
    OfxRectI bounds;
    int row;
    props->propGetPointer(pa, kOfxImagePropData, 0, &da);
    props->propGetPointer(pb, kOfxImagePropData, 0, &db);
    props->propGetPointer(po, kOfxImagePropData, 0, &dout);
    props->propGetIntN(po, kOfxImagePropBounds, 4, &bounds.x1);
    props->propGetInt(po, kOfxImagePropRowBytes, 0, &row);
    double mix = mix_of(effect, time);
    /* All three are the whole canvas, laid out alike. */
    size_t n = (size_t)(bounds.y2 - bounds.y1) * (size_t)row / sizeof(float);
    const float *fa = (const float *)da, *fb = (const float *)db;
    float *fo = (float *)dout;
    for (size_t i = 0; i < n; i++)
        fo[i] = (float)(fa[i] * (1.0 - mix) + fb[i] * mix);
    effects->clipReleaseImage(pa);
    effects->clipReleaseImage(pb);
    effects->clipReleaseImage(po);
    return kOfxStatOK;
}

static OfxStatus mix_entry(const char *action, const void *handle, OfxPropertySetHandle in, OfxPropertySetHandle out) {
    OfxImageEffectHandle effect = (OfxImageEffectHandle)handle;
    if (!strcmp(action, kOfxActionLoad))
        return load();
    if (!strcmp(action, kOfxActionDescribe))
        return mix_describe(effect);
    if (!strcmp(action, kOfxImageEffectActionDescribeInContext))
        return mix_describe_in_context(effect);
    if (!strcmp(action, kOfxImageEffectActionIsIdentity))
        return mix_is_identity(effect, in, out);
    if (!strcmp(action, kOfxImageEffectActionRender))
        return mix_render(effect, in);
    return kOfxStatReplyDefault;
}

static OfxPlugin plugin = {kOfxImageEffectPluginApi, 1, "com.editbrain.test.filter", 1, 2, set_host, entry};
static OfxPlugin mix_plugin = {kOfxImageEffectPluginApi, 1, "com.editbrain.test.mix", 1, 0, set_host, mix_entry};

OfxExport int OfxGetNumberOfPlugins(void) { return 2; }

OfxExport OfxPlugin *OfxGetPlugin(int nth) { return nth == 0 ? &plugin : nth == 1 ? &mix_plugin : 0; }
