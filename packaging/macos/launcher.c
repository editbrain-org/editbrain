// editbrain.app's own program (Contents/MacOS/editbrain): the release's Python run inside
// this process on scripts/launch.py --app, which starts the engine and then is the shell.
// The shell is this program, so the Dock and the menu bar show editbrain and its icon, and
// what macOS asks the person to allow is asked for editbrain; started as a plain python it
// would be shown as Python. The release is in Contents/Resources/editbrain.
//
//   clang -O2 -I<python>/include/python3.12 launcher.c -L<python>/lib -lpython3.12 -o editbrain
//   (scripts/make_release.py builds it and points it at the release's own libpython.)
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void die(PyStatus status) {
    PyConfig_Clear(NULL);
    Py_ExitStatusException(status);
}

int main(int argc, char **argv) {
    char found[PATH_MAX], self[PATH_MAX], root[PATH_MAX], path[PATH_MAX];
    uint32_t size = sizeof found;
    if (_NSGetExecutablePath(found, &size) != 0 || realpath(found, self) == NULL) {
        fprintf(stderr, "editbrain: can't find its own program\n");
        return 1;
    }
    // <app>/Contents/MacOS/editbrain -> <app>/Contents/Resources/editbrain
    snprintf(path, sizeof path, "%s/../../Resources/editbrain", self);
    if (realpath(path, root) == NULL) {
        fprintf(stderr, "editbrain: no release beside its program (%s)\n", path);
        return 1;
    }
    // What the shell starts itself again with (File > Restart the shell): this program.
    setenv("EDITBRAIN_APP", self, 1);

    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    config.parse_argv = 0;
    config.write_bytecode = 0;  // nothing is written into the release
    PyStatus status;
    snprintf(path, sizeof path, "%s/runtime", root);
    status = PyConfig_SetBytesString(&config, &config.home, path);
    if (PyStatus_Exception(status)) die(status);
    // The Python its helpers are started with: the release's plain one, not this program.
    snprintf(path, sizeof path, "%s/runtime/bin/python3.12", root);
    status = PyConfig_SetBytesString(&config, &config.executable, path);
    if (PyStatus_Exception(status)) die(status);
    status = PyConfig_SetBytesString(&config, &config.program_name, path);
    if (PyStatus_Exception(status)) die(status);
    snprintf(path, sizeof path, "%s/scripts/launch.py", root);
    status = PyConfig_SetBytesString(&config, &config.run_filename, path);
    if (PyStatus_Exception(status)) die(status);

    // launch.py --app, then what this was given, without what Finder adds (-psn_...).
    char **args = calloc((size_t)argc + 2, sizeof *args);
    int n = 0;
    args[n++] = path;
    args[n++] = "--app";
    for (int i = 1; i < argc; i++)
        if (strncmp(argv[i], "-psn_", 5) != 0) args[n++] = argv[i];
    status = PyConfig_SetBytesArgv(&config, n, args);
    if (PyStatus_Exception(status)) die(status);

    status = Py_InitializeFromConfig(&config);
    if (PyStatus_Exception(status)) die(status);
    PyConfig_Clear(&config);
    return Py_RunMain();
}
