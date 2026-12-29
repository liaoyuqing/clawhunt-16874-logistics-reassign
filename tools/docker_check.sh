#!/bin/sh
# Run every reproducibility check inside the pinned container image.
set -u
cd /task
python tools/grade.py --quick > /tmp/q.log 2>&1; echo "quick_exit=$?"; tail -n 8 /tmp/q.log
python tools/grade.py --solution > /tmp/s.log 2>&1; echo "solution_exit=$?"; tail -n 3 /tmp/s.log
python tools/grade.py --solution variants/alternate.patch > /tmp/a.log 2>&1; echo "alternate_exit=$?"; tail -n 3 /tmp/a.log
python tools/grade.py --trial trials/trial-01 > /tmp/t.log 2>&1; echo "trial_exit=$?"; tail -n 3 /tmp/t.log
python tools/grade.py --empty > /tmp/e.log 2>&1; echo "empty_exit=$?"; tail -n 3 /tmp/e.log
python tools/mutate.py > /tmp/m.log 2>&1; echo "mutate_exit=$?"; tail -n 2 /tmp/m.log
python tools/audit.py --selftest > /tmp/au.log 2>&1; echo "audit_selftest_exit=$?"
python tools/anti_tamper_check.py > /tmp/at.log 2>&1; echo "anti_tamper_exit=$?"; tail -n 8 /tmp/at.log
python tools/audit.py --label reference > /tmp/ar.log 2>&1; echo "audit_reference_exit=$?"
python tools/verify_provenance.py provenance.md > /tmp/p.log 2>&1; echo "provenance_exit=$?"; tail -n 5 /tmp/p.log
python tools/gen_data.py --orders 200000 --out /tmp/seed.db > /tmp/g.log 2>&1; echo "gen_data_exit=$?"; tail -n 12 /tmp/g.log
echo ALL_CONTAINER_CHECKS_DONE
