# Copyright (c) 2026 Unreached. Licensed under the terms in LICENSE.
# Decisions

- Helper scan roots stay tools and core. The summary keeps the words "callers: whole tree; helpers: tools, core". Those roots are not a setting.
- Three checks that need another repository's history are not in this tree. They covered an omitted argument on fixed commits, a clean compose, and one quiet line in a file the change set did not edit. They are absent. They are not skipped.
- The pin list that named those commits is not in this tree.
- Fixture corpus files have no copyright line. Several checks pin caller line numbers, and a leading line would move them.
- The synthetic module in the small corpora is sample_helper. The neighbouring-function check uses core/paid.py and the change-set name older.
- The short change-set label used by the non-Python count and the other synthetic checks is later.
- Corpus tokens are generic: MARK, mark.yaml, configure, chosen, schedule_id, entry_details, outer_details, and _inner.
- This tree has no README. The public README is written separately.
- The licence file is the MIT text, with the copyright line "Copyright (c) 2026 Unreached", and no added header line. pyproject names that licence as MIT.
- The build needs setuptools 77.0.0 or later. Older setuptools rejects the SPDX licence string.
- main takes no arguments when the installed command calls it, and then reads sys.argv[1:].
