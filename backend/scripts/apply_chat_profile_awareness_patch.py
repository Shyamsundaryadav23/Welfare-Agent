#!/usr/bin/env python3
"""Safely install the RC6 chat profile-awareness patch.

Run from the project root or backend directory:
  python backend/scripts/apply_chat_profile_awareness_patch.py          # dry run
  python backend/scripts/apply_chat_profile_awareness_patch.py --apply  # install
"""
from __future__ import annotations
import argparse, hashlib, shutil
from datetime import datetime
from pathlib import Path
SCRIPT=Path(__file__).resolve()
BACKEND=SCRIPT.parents[1]
PROJECT=BACKEND.parent
PATCH_ROOT=BACKEND/"patches"/"chat_profile_awareness"
FILES={
    'backend/app/chat/service.py': ('236fbd6d0cd5ebc4ce41bdc9a89f6506f814eaa42cccf68cd3533ccbcefafa92', '315d12a312b50ab0ac792ef0638a7beb2a959d3f833f2d12f0e4fed0140b849d'),
    'backend/app/chat/intents.py': ('234fbcd0227f64e08fd6eb29a23260dd3997a8fbe820da6479634c2ee10bc05e', '2179ec75075eefe120eaf9cb157027925b258d362a3f6ab221b8fa0f28cf8039'),
    'backend/app/chat/prompts.py': ('e0f70b30420d3fc87cefd1d43ea5b08b21a01c90d1e97614e1b51ae3033896b1', '0c7f95dfd025095e94f392f3bc54aee271db44735a5b388e996f88b8d391a97b'),
    'backend/app/chat/text.py': ('b6779c5bd2bb646c9dca161f3e07fef58ca8a49bd906b86ad53085441631bd0a', '8580f67594b1061a1fb009f54fa38d732efe79f441e8bf137ee8dae20cdb9fcd'),
    'backend/tests/test_chat_units.py': ('c24ce45076f68340ed9b21fd4d1d5d9ec07f9fd4f882ac3868fe7f4a50d390a5', '85e93fdfe1a6e2f877ef1bf7c719200b09b3109f333856688a178c062e018790'),
    'frontend/src/components/ChatBubble.tsx': ('a9334a834e7488a79e8de00cd0f734a65b92705b067e92b580353f96b1cb756c', '7e522f483e9aa81cba31877eeaed02633de1a0a4253f6533890b7347f779073c'),
}
def digest(path:Path)->str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
def main()->int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply",action="store_true",help="install verified changes")
    args=parser.parse_args()
    plan=[]; problems=[]
    for rel,(old_hash,new_hash) in FILES.items():
        target=PROJECT/rel
        replacement=PATCH_ROOT/rel
        if not target.is_file() or not replacement.is_file():
            problems.append(f"Missing target or patch file: {rel}"); continue
        current=digest(target); bundled=digest(replacement)
        if bundled!=new_hash:
            problems.append(f"Bundled patch fingerprint mismatch: {rel}")
        elif current==new_hash:
            plan.append((rel,"already"))
        elif current==old_hash:
            plan.append((rel,"replace"))
        else:
            problems.append(f"Local file differs from expected RC6 baseline: {rel} (sha256={current})")
    if problems:
        print("ERROR: no files changed. Resolve these version mismatches first:")
        for item in problems: print(" -",item)
        return 2
    replacements=[rel for rel,status in plan if status=="replace"]
    if not replacements:
        print("ALREADY APPLIED: all six chat profile-awareness files match the patched versions.")
        return 0
    print("DRY RUN OK: all six source files match the expected RC6 baseline.")
    print("Files to update:")
    for rel in replacements: print(" -",rel)
    if not args.apply:
        print("No files changed. Re-run with --apply."); return 0
    stamp=datetime.now().strftime("%Y%m%d_%H%M%S")
    backups=[]
    try:
        for rel in replacements:
            target=PROJECT/rel
            backup=target.with_name(target.name+f".bak_chat_profile_awareness_{stamp}")
            shutil.copy2(target,backup); backups.append((target,backup))
        for rel in replacements:
            target=PROJECT/rel
            temp=target.with_suffix(target.suffix+".chatpatch.tmp")
            shutil.copy2(PATCH_ROOT/rel,temp); temp.replace(target)
        for rel in replacements:
            target=PROJECT/rel
            if digest(target)!=FILES[rel][1]: raise RuntimeError(f"post-write fingerprint mismatch: {rel}")
            if target.suffix==".py": compile(target.read_text(encoding="utf-8"),str(target),"exec")
    except Exception as exc:
        for target,backup in reversed(backups):
            if backup.exists(): shutil.copy2(backup,target)
        print(f"ERROR: patch failed; original files restored: {type(exc).__name__}: {exc}")
        return 3
    print("PATCH APPLIED: profile summary and scheme-discovery routing are installed.")
    print("Backups:")
    for target,backup in backups: print(f" - {backup}")
    print("No database, eligibility rule, retrieval index, scheme review status or profile data was changed.")
    return 0
if __name__=="__main__": raise SystemExit(main())
