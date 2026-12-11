# RoBo 小卜 · 像素吉祥物素材

录屏《一句话的事》里的小萝卜「小卜」。透明背景，14 个动作，可直接用于文章、封面、PPT 与网页。

- 网格：**16 × 18** 正方形像素；PNG 底部即脚底（便于“站在”界面元素的上边缘）。
- PNG：**256 × 288**，RGBA 透明，最近邻 16 倍放大。
- SVG：`viewBox="0 0 16 18"`，纯色方块，任意尺寸无损。
- 调色板：`palette.json`。
- 单一事实源：`robo-pixel-tour/mascot.js`；由 `tools/export_mascot.mjs` + `tools/export_mascot_png.py` 导出。

## 动作

| 文件名 | 动作 | 网格参数 |
|---|---|---|
| `robo-mascot-idle` | 站立 / 待机 | `eyes:'n'` |
| `robo-mascot-blink` | 眨眼 | `eyes:'blink'` |
| `robo-mascot-look-left` | 看左 | `eyes:'l'` |
| `robo-mascot-look-right` | 看右 | `eyes:'r'` |
| `robo-mascot-look-up` | 看上 | `eyes:'u'` |
| `robo-mascot-look-down` | 看下 | `eyes:'d'` |
| `robo-mascot-surprised` | 惊讶 | `eyes:'wide'` |
| `robo-mascot-happy` | 开心（举手 + 笑 + 腮红） | `eyes:'happy', arms:'up', mouth:'smile'` |
| `robo-mascot-wave` | 招手 | `eyes:'n', arms:'wave', mouth:'smile'` |
| `robo-mascot-walk-a` | 走路 A | `legs:'walkA'` |
| `robo-mascot-walk-b` | 走路 B | `legs:'walkB'` |
| `robo-mascot-jump` | 跳跃（收腿 + 举手） | `eyes:'wide', arms:'up', legs:'tuck'` |
| `robo-mascot-sit` | 坐下 | `legs:'tuck'` |
| `robo-mascot-sleep` | 睡觉 | `eyes:'shut', legs:'tuck'` |

组合建议（与录屏一致）：

- **走路**：`walk-a` / `walk-b` 以约 0.22 s 交替。
- **眨眼**：待机 3–4 s 插一帧 `blink`，约 80 ms。
- **跳跃**：`idle` 预备蹲（squash）→ `jump` 上升（stretch）→ `jump` 下落 → `idle` 落地（squash）。
- **坐着**：`sit` 用在桌沿、输入框、卡片上边缘；`sleep` 可加 `ZED`（见 `mascot.js`）。

## 用法

```html
<img src="brand/mascot/png/robo-mascot-happy.png" width="128" height="144"
     style="image-rendering:pixelated" alt="小卜">
```

- **只能按整数倍缩放**（64 / 96 / 128 / 192 / 256 宽），并加 `image-rendering: pixelated`；非整数倍会把像素插值糊掉。
- 面向左：`transform: scaleX(-1)`。
- 落地压缩：`transform: scale(1.08, .92); transform-origin: 50% 100%`；起跳拉伸：`scale(.96, 1.08)`。
- 最小建议高度 48 px；再小表情会糊。印刷或大屏用 SVG。
- 珊瑚 `#ff5c46` 是品牌色，不要改色；也避免在图标内部加渐变、阴影或圆角。

## 文件

- `png/` — 14 张透明 PNG（256 × 288）
- `svg/` — 14 个矢量像素图
- `robo-mascot-sheet.png` — 带标签的动作总表（浅色底，仅供查阅）
- `preview.html` — 动作表 + 动效预览（浏览器打开即可）
- `palette.json` — 网格尺寸与调色板

## 重新导出

```sh
cd robo-pixel-tour
node tools/export_mascot.mjs
"$HOME/lemo-opuscar/.venv/Scripts/python.exe" tools/export_mascot_png.py \
  out/mascot/poses.json "E:/my_project/my_agent/docs/assets/brand/mascot"
```

吉祥物为 RoBo 项目原创，随项目素材使用。
