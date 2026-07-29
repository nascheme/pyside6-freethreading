// Copyright (C) 2026 The Qt Company Ltd.
// SPDX-License-Identifier: LicenseRef-Qt-Commercial OR LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only

#ifndef SBK_GILREPLACEMENT_H
#define SBK_GILREPLACEMENT_H

#include "sbkpython.h"
#include "shibokenmacros.h"

#ifdef Py_GIL_DISABLED
#  include <cstdint>
#  if defined(Py_LIMITED_API)
// Under the limited API (abi3t) cpython/pylock.h is not exposed, but PyMutex is
// the interpreter's own free-threading lock primitive and exactly what we need:
// a thread parked on it detaches from the runtime, so a stop-the-world can
// always complete. The type is a single zero-initializable byte and the two
// entry points are exported functions, so we declare the little we use here.
extern "C" {
typedef struct PyMutex { uint8_t _bits; } PyMutex;
PyAPI_FUNC(void) PyMutex_Lock(PyMutex *m);
PyAPI_FUNC(void) PyMutex_Unlock(PyMutex *m);
}
#  endif
#endif

namespace Shiboken {

// The "own GIL".
//
// On a free-threaded build (Py_GIL_DISABLED) the real interpreter GIL is off,
// so several Python threads may enter shiboken concurrently. The BindingManager
// wrapper registry is already protected by its own lock, but the *per-object*
// bookkeeping (ownership flags, parent-child graph, wrapper lifecycle) is not.
//
// This is a single, process-wide *reentrant* lock that serializes exactly that
// bookkeeping. Effect: the Qt/shiboken object graph stays effectively
// single-threaded (which is what the free-threading contract requires: GUI
// single-threaded), while pure-Python threads that never enter shiboken run
// truly in parallel. A single reentrant lock cannot deadlock against itself,
// so there is no lock-ordering problem to reason about.
//
// The physical lock is a CPython PyMutex rather than a std::mutex on purpose: a
// thread that blocks on a PyMutex detaches from the interpreter while parked, so
// a free-threaded stop-the-world (cyclic GC or qsbr memory reclamation) can
// always reach a safe point. A raw std::mutex holder that triggers a
// stop-the-world while other threads are blocked (attached) on the mutex would
// deadlock the runtime; PyMutex avoids that by construction.
//
// On a normal (GIL-enabled) build the guard compiles to nothing.

#ifdef Py_GIL_DISABLED

// The mutex and the per-thread nesting depth must be a single instance in the
// process. Defining them in this header gives every shared library that
// includes it - libshiboken, libpyside and every generated module - a copy of
// its own, because -fvisibility=hidden keeps the symbols private to each
// library. The lock would then only exclude callers that happen to live in the
// same library. Both are defined in basewrapper.cpp and exported; the nesting
// depth is handed out by reference so callers can still treat it as a counter.
LIBSHIBOKEN_API PyMutex &objectGraphMutex();

// Runtime kill switch (read once). Set PYSIDE_OWN_GIL=0 to disable the lock,
// which is what the free-threading stress harness uses for its A/B proof:
// without the lock the stress must crash, with it it must survive.
LIBSHIBOKEN_API bool ownGilEnabled();

// Per-thread nesting depth. The physical mutex is held at most once per thread;
// the counter tracks reentrancy so the lock can be released fully around a
// blocking call and re-acquired afterwards (mirrors PyEval_Save/RestoreThread).
LIBSHIBOKEN_API int &ownGilDepth();

class ObjectGraphGuard
{
public:
    ObjectGraphGuard(const ObjectGraphGuard &) = delete;
    ObjectGraphGuard &operator=(const ObjectGraphGuard &) = delete;
    ObjectGraphGuard(ObjectGraphGuard &&) = delete;
    ObjectGraphGuard &operator=(ObjectGraphGuard &&) = delete;

    ObjectGraphGuard() : m_active(ownGilEnabled())
    {
        // Only the outermost guard on a thread takes the physical lock; nested
        // guards just bump the depth. PyMutex_Lock detaches the thread while it
        // parks, so blocking here never stalls a stop-the-world.
        if (m_active && ownGilDepth()++ == 0)
            PyMutex_Lock(&objectGraphMutex());
    }
    ~ObjectGraphGuard()
    {
        if (m_active && --ownGilDepth() == 0)
            PyMutex_Unlock(&objectGraphMutex());
    }

private:
    bool m_active;
};

// Release the own GIL around a blocking call and re-acquire it afterwards.
// save() records the current nesting depth, resets it to 0 and releases the
// mutex; that way re-entrant calls that happen *during* the blocking call
// (e.g. a C++ virtual calling back into Python) correctly re-acquire the free
// mutex. restore() re-acquires the mutex and restores the saved depth. The
// saved depth lives in a generated local, exactly like PyThreadState *_save.
inline int objectGraphSaveThread()
{
    if (!ownGilEnabled() || ownGilDepth() == 0)
        return 0;
    const int saved = ownGilDepth();
    ownGilDepth() = 0;
    PyMutex_Unlock(&objectGraphMutex());
    return saved;
}

inline void objectGraphRestoreThread(int saved)
{
    if (!ownGilEnabled() || saved == 0)
        return;
    PyMutex_Lock(&objectGraphMutex());
    ownGilDepth() = saved;
}

// Scoped form of the above, for hand-written code. Wrap it around a blocking Qt
// call together with Py_BEGIN_ALLOW_THREADS: releasing only the GIL is not enough,
// a thread that blocks while holding the own GIL deadlocks against the thread that
// has to run for it to be unblocked (e.g. Qt::BlockingQueuedConnection).
class ObjectGraphRelease
{
public:
    ObjectGraphRelease(const ObjectGraphRelease &) = delete;
    ObjectGraphRelease &operator=(const ObjectGraphRelease &) = delete;
    ObjectGraphRelease(ObjectGraphRelease &&) = delete;
    ObjectGraphRelease &operator=(ObjectGraphRelease &&) = delete;

    ObjectGraphRelease() : m_saved(objectGraphSaveThread()) {}
    ~ObjectGraphRelease() { objectGraphRestoreThread(m_saved); }

private:
    int m_saved;
};

#else

class ObjectGraphGuard
{
public:
    // Not "= default": a trivial type makes every generated instance an
    // unused variable, which is thousands of warnings on a classic build.
    ObjectGraphGuard() {}
    ~ObjectGraphGuard() {}
};

inline int objectGraphSaveThread() { return 0; }
inline void objectGraphRestoreThread(int) {}

class ObjectGraphRelease
{
public:
    // Not "= default", see ObjectGraphGuard above.
    ObjectGraphRelease() {}
    ~ObjectGraphRelease() {}
};

#endif // Py_GIL_DISABLED

} // namespace Shiboken

#endif // SBK_GILREPLACEMENT_H
