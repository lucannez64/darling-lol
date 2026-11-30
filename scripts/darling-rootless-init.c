// SPDX-License-Identifier: GPL-3.0-only
//
// Preloaded only into the rootless Darling executable by
// scripts/darling-rootless.sh. It takes namespace root (a subordinate host UID,
// not host root) as the effective IDs after exec, keeping the real IDs as the
// user's.
//
// Doing this before exec does not work everywhere. bubblewrap sets
// no_new_privs, and older kernels (5.15 in issue #383) reset the effective IDs
// to the real ones on any exec where they differ under no_new_privs, setuid
// file or not. Darling then sees euid != 0 and refuses to start.
// After exec there is no such reset: the process keeps the namespace-scoped
// CAP_SETUID/CAP_SETGID it inherited as ambient capabilities from
// scripts/fhs-entry.sh, so seteuid(0) succeeds.
//
// The constructor does nothing unless the runner asked for it, and it removes
// itself from LD_PRELOAD first so Darling's children never load it. If the
// switch fails, Darling's own check reports the missing root.

#define _GNU_SOURCE
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define REQUEST_ENV "DARLING_ROOTLESS_INIT_REQUEST"
#define SAVED_PRELOAD_ENV "DARLING_ROOTLESS_SAVED_LD_PRELOAD"

__attribute__((constructor)) static void darling_rootless_init(void)
{
	const char* request = getenv(REQUEST_ENV);
	if (request == NULL || strcmp(request, "1") != 0)
		return;

	const char* saved = getenv(SAVED_PRELOAD_ENV);
	if (saved != NULL && saved[0] != '\0')
		setenv("LD_PRELOAD", saved, 1);
	else
		unsetenv("LD_PRELOAD");
	unsetenv(SAVED_PRELOAD_ENV);
	unsetenv(REQUEST_ENV);

	// A failure leaves the IDs as they were; Darling's own check reports it.
	if (getegid() != 0 && setegid(0) != 0)
		return;
	if (geteuid() != 0 && seteuid(0) != 0)
		return;
}
