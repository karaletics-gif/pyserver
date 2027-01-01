"""
scripts/run_all_tests.py – Cross-platform runner for all PyServer unit and smoke suites.

Usage:
  python scripts/run_all_tests.py
"""

from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SUITES: list[list[str]] = [
    ["-m", "modules.auth.test_auth"],
    ["-m", "modules.test_orm"],
    ["-m", "database.test_installer"],
    ["-m", "database.test_py_schema"],
    ["-m", "cms.content.test_content"],
    ["-m", "templates.test_template"],
    ["-m", "templates.test_includes"],
    ["-m", "templates.test_integration"],
    ["-m", "modules.admin.test_appearance"],
    ["-m", "modules.admin.test_customizer"],
    ["test_post_editor.py"],
    ["test_final.py"],
    ["tests/smoke_phase0.py"],
    ["tests/smoke_phase1_roles_users.py"],
    ["tests/smoke_phase1_taxonomies.py"],
    ["tests/smoke_phase1_lifecycle.py"],
    ["tests/smoke_phase1_content_pipeline.py"],
    ["tests/smoke_phase1_infra_auth.py"],
    ["tests/smoke_phase1_user_polish.py"],
    ["tests/smoke_phase2_comments.py"],
    ["tests/smoke_phase2_media.py"],
    ["tests/smoke_phase2_discovery.py"],
    ["tests/smoke_phase2_settings_enqueue.py"],
    ["tests/smoke_phase2_security_sessions.py"],
    ["tests/smoke_phase3_plugins.py"],
    ["tests/smoke_phase3_rest_v2.py"],
    ["tests/smoke_phase3_tools.py"],
    ["tests/smoke_phase3_cache_search.py"],
    ["tests/smoke_phase3_appearance.py"],
    ["tests/smoke_phase3_ops_i18n_sec.py"],
    ["tests/smoke_phase4_blocks.py"],
    ["tests/smoke_phase4_fse_fonts.py"],
    ["tests/smoke_phase4_modern_apis.py"],
    ["tests/smoke_phase4_abilities_ai.py"],
    ["tests/smoke_phase5_network_legacy.py"],
    ["tests/smoke_phase6_db_reliability.py"],
    ["tests/smoke_phase6_runtime.py"],
    ["tests/smoke_phase6_wiring.py"],
    ["tests/smoke_phase6_2fa_ui.py"],
    ["tests/smoke_phase7_queries.py"],
    ["tests/smoke_phase7_admin_dx.py"],
    ["tests/smoke_phase7_i18n.py"],
    ["tests/smoke_phase8_editor_ux.py"],
    ["tests/smoke_phase8_fse_frontend.py"],
    ["tests/smoke_phase8_block_canvas.py"],
    ["tests/smoke_phase9_themes.py"],
    ["tests/smoke_phase9_a11y_ux.py"],
    ["tests/smoke_phase10_deploy_cache.py"],
    ["tests/smoke_phase10_integrations.py"],
    ["tests/smoke_part13_release_updater.py"],
]


def main() -> int:
    env = os.environ.copy()
    env["DB_PATH"] = ":memory:"
    failed: list[str] = []
    for args in SUITES:
        label = " ".join(args)
        proc = subprocess.run(
            [sys.executable, *args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            print(f"PASS: python {label}")
        else:
            print(f"FAIL: python {label} (exit {proc.returncode})")
            tail = (proc.stdout + "\n" + proc.stderr).strip().splitlines()[-20:]
            for line in tail:
                print(f"  {line}")
            failed.append(label)
    print(f"\nSUMMARY: {len(SUITES) - len(failed)}/{len(SUITES)} suites passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
