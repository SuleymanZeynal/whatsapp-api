"""
Bütün botları eyni anda işə salır (bir platforma kimi).

İşə salmaq:
    export VIDEO_BOT_TOKEN="..."
    export AVATAR_BOT_TOKEN="..."
    export MUSIC_BOT_TOKEN="..."
    export SAFETY_BOT_TOKEN="..."
    export QUIZ_BOT_TOKEN="..."
    python run_all.py

Qeyd: hər bot ayrıca proses kimi işləyir, ona görə biri xəta versə
digərləri işləməyə davam edir.
"""

import os
import subprocess
import sys
import time

BOTS = [
    ("🎬 video_bot", "video_bot.bot"),
    ("🖼️  avatar_bot", "avatar_bot.bot"),
    ("🎵 music_bot", "music_bot.bot"),
    ("🛡  safety_bot", "safety_bot.bot"),
    ("🎓 quiz_bot", "quiz_bot.bot"),
]

# Web paneli də işə salmaq üçün: export RUN_PANEL=1
if os.environ.get("RUN_PANEL", "1") != "0":
    BOTS.append(("📊 web panel", "web.app"))


def main() -> None:
    procs = []
    for label, module in BOTS:
        print(f"Başladılır: {label}")
        procs.append((label, subprocess.Popen([sys.executable, "-m", module])))

    print("\n✅ Bütün botlar işə düşdü. Dayandırmaq üçün Ctrl+C bas.\n")
    try:
        while True:
            time.sleep(5)
            # Əgər hansısa bot dayanıbsa, xəbərdar et
            for label, proc in procs:
                if proc.poll() is not None:
                    print(f"⚠️  {label} dayandı (kod: {proc.returncode}).")
    except KeyboardInterrupt:
        print("\nDayandırılır...")
        for _label, proc in procs:
            proc.terminate()


if __name__ == "__main__":
    main()
