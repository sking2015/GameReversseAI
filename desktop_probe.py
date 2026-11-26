import time
from pathlib import Path
import mss
import mss.tools

output = Path("evidence/screenshots")
output.mkdir(parents=True, exist_ok=True)

print("5秒后开始采集，请切换到正常运行的游戏窗口")
time.sleep(5)

with mss.mss() as sct:
    monitor = sct.monitors[1]

    for i in range(10):
        image = sct.grab(monitor)

        path = output / f"frame_{i:03d}.png"

        mss.tools.to_png(
            image.rgb,
            image.size,
            output=str(path)
        )

        print(f"Captured: {path}")
        time.sleep(1)

print("采集完成")