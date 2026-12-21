"""task_info(TASK_EXTMOD_INFO) compatibility tests in darlingserver.

Verifies that darlingserver handles TASK_EXTMOD_INFO (flavor 19) for both
task ports and task_name ports (as obtained via task_name_for_pid), validates
TASK_EXTMOD_INFO_COUNT, copies extmod_statistics, zeroes task_uuid, and tracks
cross-process task_for_pid calls in extmod_statistics.
"""
from pathlib import Path
import shutil
import unittest

import test_runtime_compatibility as sources
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_sources import patched_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TASK_C = 'duct-tape/src/task.c'


def task_c_added():
    # #412: upstream darlingserver aca01f82 carries the TASK_EXTMOD_INFO case; the queue adds
    # the task_for_pid counters (rclol-extmod-task-for-pid). Both are read from the patched file.
    return patched_text('darlingserver', TASK_C)


@unittest.skipUnless(shutil.which('cc'), 'C compiler required')
class TaskExtmodInfoTests(unittest.TestCase):
    run_c = sources.CompatibilityChecks.run_c

    def test_patch_handles_task_extmod_info_and_tracks_cross_pid_lookup(self):
        added = task_c_added()
        self.assertIn('case TASK_EXTMOD_INFO:', added)
        self.assertIn('if (*task_info_count < TASK_EXTMOD_INFO_COUNT)', added)
        self.assertIn('memset(info->task_uuid, 0, sizeof(info->task_uuid));', added)
        self.assertIn('info->extmod_statistics = xtask->extmod_statistics;', added)
        self.assertIn('*task_info_count = TASK_EXTMOD_INFO_COUNT;', added)
        counted = added[added.index('static kern_return_t task_for_pid_internal('):]
        counted = counted[:counted.index('\n}')]
        self.assertIn('if (flavor == TASK_FLAVOR_CONTROL && &looked_up_task->xnu_task != current_task()) {', counted)
        self.assertIn('current_task()->extmod_statistics.task_for_pid_caller_count++;', counted)
        self.assertIn('looked_up_task->xnu_task.extmod_statistics.task_for_pid_count++;', counted)
        self.assertLess(counted.index('task_port_allowed('), counted.index('task_for_pid_count++;'))

    def test_task_extmod_info_case_behavior(self):
        added = task_c_added()
        start = added.index('case TASK_EXTMOD_INFO:')
        end = added.index('};', start) + 2
        case_body = added[start:end]

        self.run_c(r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>

#define KERN_SUCCESS 0
#define KERN_INVALID_ARGUMENT 4
#define TASK_EXTMOD_INFO 19

struct vm_extmod_statistics {
	int64_t task_for_pid_count;
	int64_t task_for_pid_caller_count;
	int64_t thread_creation_count;
	int64_t thread_creation_caller_count;
	int64_t thread_set_state_count;
	int64_t thread_set_state_caller_count;
};

struct task_extmod_info {
	unsigned char task_uuid[16];
	struct vm_extmod_statistics extmod_statistics;
};

typedef struct task_extmod_info* task_extmod_info_t;
typedef uint32_t mach_msg_type_number_t;
typedef int32_t kern_return_t;
typedef int32_t task_flavor_t;
typedef int32_t* task_info_t;

#define TASK_EXTMOD_INFO_COUNT ((mach_msg_type_number_t)(sizeof(struct task_extmod_info) / sizeof(int32_t)))

struct fake_task {
	struct vm_extmod_statistics extmod_statistics;
};
typedef struct fake_task* task_t;

static kern_return_t run_task_info(task_t xtask, task_flavor_t flavor,
	task_info_t task_info_out, mach_msg_type_number_t* task_info_count)
{
	switch (flavor) {
''' + case_body + r'''
		default:
			return KERN_INVALID_ARGUMENT;
	}
}

int main(void)
{
	assert(TASK_EXTMOD_INFO_COUNT == 16);

	struct fake_task t;
	memset(&t, 0, sizeof(t));
	t.extmod_statistics.task_for_pid_count = 2;
	t.extmod_statistics.task_for_pid_caller_count = 3;

	struct task_extmod_info out;
	memset(&out, 0xaa, sizeof(out));

	/* Undersized count is rejected cleanly. */
	mach_msg_type_number_t count = TASK_EXTMOD_INFO_COUNT - 1;
	assert(run_task_info(&t, TASK_EXTMOD_INFO, (task_info_t)&out, &count) == KERN_INVALID_ARGUMENT);

	/* Oversized count succeeds, zeroes task_uuid, copies counters, and clamps count. */
	count = TASK_EXTMOD_INFO_COUNT + 4;
	assert(run_task_info(&t, TASK_EXTMOD_INFO, (task_info_t)&out, &count) == KERN_SUCCESS);
	assert(count == TASK_EXTMOD_INFO_COUNT);
	for (size_t i = 0; i < sizeof(out.task_uuid); i++)
		assert(out.task_uuid[i] == 0);
	assert(out.extmod_statistics.task_for_pid_count == 2);
	assert(out.extmod_statistics.task_for_pid_caller_count == 3);
	assert(out.extmod_statistics.thread_creation_count == 0);
	assert(out.extmod_statistics.thread_set_state_count == 0);
	return 0;
}
''')


if __name__ == '__main__':
    unittest.main()
