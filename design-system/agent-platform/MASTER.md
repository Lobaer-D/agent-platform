# 智能体平台 · 设计系统（Master）

> 适用范围：`user-web`（用户端）与 `admin-web`（管理端）。
> 页面级差异见 `pages/`，页面文件优先于本文件。
> 生成依据：ui-ux-pro-max 检索结果（Minimalism & Swiss Style）+ 现有 `user-web/src/index.css` 与 `admin-web` 主题配置。

---

## 1. 设计方向

| 项 | 决策 |
|---|---|
| 风格 | **Minimalism & Swiss Style** — 克制、网格化、高对比、留白清晰 |
| 产品气质 | 企业内部生产力工具，不卖货、不炫技 |
| 动效密度 | 用户端 4/10（标准），管理端 3/10（克制） |
| 信息密度 | 用户端 6/10（标准），管理端 8/10（紧凑） |
| 视觉重心 | 内容与数据本身，UI 框架退到背景 |

**模式支持**：亮色为主，暗色需成对设计（`user-web` 已有 `.dark` 变体）。

### 反模式（明确不做）

- 落地页结构：Hero / 产品视频 / 价格表 / CTA 区块（检索命中的 `Product Demo + Features`、`Real-Time Landing` 模式**不适用**于内部工具页）。
- 玻璃拟态堆叠、霓虹渐变、装饰性光斑。
- Emoji 当图标；图标风格混用（线性/填充、描边粗细不一致）。
- 长任务用全屏 spinner 阻塞；流式回答等全文完成再渲染。
- 纯悬停才出现的操作（触屏不可达）；纯颜色表达状态。

---

## 2. 颜色

### 2.1 基础语义色（两端统一）

| Token | 值 | 用途 |
|---|---|---|
| `--background` | `#F4F5F6` | 页面底色 |
| `--surface` / `--card` | `#FFFFFF` | 卡片、表格、弹层 |
| `--foreground` | `#18191C` | 主文字、主按钮 |
| `--muted-foreground` | `#6B6F76` | 次要文字、时间戳 |
| `--border` | `#E5E7EB` | 分隔线、输入框描边 |
| `--brand` | `#FF5C46` | RoBo 品牌强调色：logo、主按钮、选中态 |
| `--brand-text` | `#CC3A24` | 珊瑚红文字/链接（白底 AA 5.0:1） |
| `--accent` | `rgba(255, 92, 70, 0.10)` | 选中态、强调底色 |
| `--accent-border` | `rgba(255, 92, 70, 0.45)` | 强调描边、聚焦辅助 |
| `--ring` | `rgba(24, 25, 28, 0.22)` | 键盘焦点环 |
| `--destructive` | `#DC2626` | 删除、危险操作 |

### 2.2 状态色（必须带图标或文字，不得只靠颜色）

| 状态 | 文字/图标色 | 底色 |
|---|---|---|
| 成功 / 启用 | `#15803D` | `#F0FDF4` |
| 警告 / 待处理 | `#B45309` | `#FFFBEB` |
| 错误 / 失败 | `#B91C1C` | `#FEF2F2` |
| 信息 / 运行中 | `#0E7490` | `#ECFEFF` |

### 2.3 已核验的对比度（WCAG AA）

| 前景 / 背景 | 比值 | 结论 |
|---|---|---|
| `#6B6F76` / `#FFFFFF` | 5.05:1 | 通过（正文可用） |
| `#6B6F76` / `#F4F5F6` | 4.62:1 | 通过（仅限正文，勿再调浅） |
| `#18191C` / `#F4F5F6` | 16.10:1 | 通过 |
| `#B91C1C` / `#F4F5F6` | 5.93:1 | 通过 |
| `#15803D` / `#F4F5F6` | 4.59:1 | 通过 |
| `#B45309` / `#F4F5F6` | 4.60:1 | 通过 |
| `#FF5C46` / `#FFFFFF` | **3.06:1** | ❌ 不可用于小号正文；用于填充、图标、大字号 |
| `#1A0C09` / `#FF5C46` | 6.24:1 | 通过（珊瑚红按钮上的深色文字） |
| `#CC3A24` / `#FFFFFF` | 5.00:1 | 通过（珊瑚红链接/正文） |
| `#FF5C46` / `#0A0A0B` | 6.48:1 | 通过（深色落地页） |

> 珊瑚红 `#FF5C46` 是品牌强调色，不是正文色。小号强调文字用 `#CC3A24`；
> 珊瑚红按钮上使用深色文字 `#1A0C09`，不要用白色。强调文字也可用
> `#18191C` + 珊瑚红下划线/左侧竖条表达。

### 2.4 管理端主题映射（antd ConfigProvider）

```tsx
<ConfigProvider
  locale={zhCN}
  theme={{
    token: {
      colorPrimary: '#FF5C46',
      colorInfo: '#FF5C46',
      colorLink: '#CC3A24',
      colorTextLightSolid: '#1A0C09',
      colorText: '#18191C',
      colorTextSecondary: '#6B6F76',
      colorBorder: '#E5E7EB',
      colorBgLayout: '#F4F5F6',
      colorError: '#B91C1C',
      borderRadius: 10,
      fontFamily:
        "'Geist Variable', -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
      controlHeight: 36,
    },
    components: {
      Layout: { siderBg: '#18191C', headerBg: '#FFFFFF' },
      Table: { headerBg: '#FAFAFA', rowHoverBg: '#F7F8F9' },
      Menu: {
        darkItemColor: 'rgba(255, 255, 255, 0.85)',
        darkItemSelectedColor: '#1A0C09',
        darkItemSelectedBg: '#FF5C46',
      },
    },
  }}
/>
```

> 现状：`admin-web` 已按上表接入珊瑚红主色（`admin-web/src/main.tsx`），
> 与用户端的品牌强调色一致；中性文字色仍为 `#18191C`。

---

## 3. 字体

| 角色 | 字体 | 说明 |
|---|---|---|
| 界面 / 正文 | **Geist Variable** | 两端统一；管理端需新增 `@fontsource-variable/geist` |
| 代码 / 路径 / ID | **Geist Mono Variable** | 仅限代码、模型名、trace id |
| 中文回退 | PingFang SC / Microsoft YaHei / Noto Sans SC | 不额外引入中文字体包 |
| 数字 | `font-variant-numeric: tabular-nums` | 表格、统计、耗时、token 数 |

**字号阶梯**：12 / 13 / 14 / 16 / 20 / 24 / 32（px）。
正文 14px（管理端）/ 15–16px（用户端消息），行高 1.5–1.65，单行 65–75 字符。

> 检索建议的 Inter / Fira Code 与现有 Geist 体系冲突，不采用；Geist 已满足 Swiss 风格的中性几何要求。

---

## 4. 间距 / 圆角 / 层级

- 间距基数 **4px**，常用 4 / 8 / 12 / 16 / 24 / 32 / 48。
- 用户端圆角 `--radius: 16px`（卡片 16、控件 10、标签 999）；管理端 10px（antd `borderRadius: 10`）。
- 阴影只分两级：
  - `--shadow-sm`: `0 1px 2px rgba(0,0,0,.05)`
  - `--shadow-md`: `0 10px 15px -3px rgba(0,0,0,.10), 0 4px 6px -2px rgba(0,0,0,.05)`
- z-index 阶梯：`0 / 10 / 20 / 40 / 100 / 1000`（内容 / 吸顶 / 浮层 / 弹窗 / toast）。
- 触控目标 ≥ 44×44px；相邻目标间距 ≥ 8px。桌面端图标按钮视觉 32px，热区补到 44px。

---

## 5. 动效

| Token | 值 | 用途 |
|---|---|---|
| `--motion-fast` | 120ms | 按压、hover 颜色 |
| `--motion-base` | 180ms | 展开/收起、消息进入 |
| `--motion-slow` | 280ms | 抽屉、弹窗 |
| `--motion-exit` | 120ms | 退出（约为进入的 60–70%） |
| 缓动 | `cubic-bezier(.2,.8,.2,1)` 进入 / `cubic-bezier(.4,0,1,1)` 退出 |

规则：

- 只动 `transform` / `opacity`；不动 `width` / `height` / `top` / `left`。
- 一次视图内不超过 1–2 个主动效元素。
- 列表错峰 30–50ms/项；表格行**不做** overshoot 弹跳。
- 必须可中断；动画不得阻塞输入。
- `@media (prefers-reduced-motion: reduce)` 下直接呈现终态。

---

## 6. 无障碍基线（交付前逐条检查）

- [ ] 正文对比度 ≥ 4.5:1，大字/图标 ≥ 3:1（见 §2.3）。
- [ ] 所有交互元素有可见焦点环（2px，`--ring`），不得 `outline: none` 无替代。
- [ ] 键盘可达：Tab 顺序 = 视觉顺序；Esc 关闭弹层/停止生成；Enter 发送（输入法组字中不触发）。
- [ ] 图标按钮有 `aria-label`；图标+文字的装饰图标 `aria-hidden="true"`。
- [ ] 状态不只靠颜色：标签带图标或文字。
- [ ] 表单字段有可见 `<label>`，错误信息在字段下方并用 `aria-describedby` 关联。
- [ ] 吸顶栏/输入框不得遮挡聚焦元素（WCAG 2.2 focus-not-obscured）。
- [ ] 弹层焦点陷阱 + 关闭后焦点归还触发按钮。
- [ ] 加载态用骨架屏（>1s）而非全屏 spinner。
- [ ] 375px / 768px / 1024px / 1440px 四档验证，无横向滚动。

---

## 7. 跨端一致性

| 维度 | user-web | admin-web |
|---|---|---|
| 主色 | `#18191C` | `#18191C` |
| 页面底色 | `#F4F5F6` | `#F4F5F6` |
| 品牌强调色 | 珊瑚红 `#FF5C46`，10% 底 / 45% 边 | `colorPrimary: #FF5C46`，菜单选中同源 |
| 文字链接 | `#CC3A24`（AA） | `colorLink: #CC3A24` |
| 字体 | Geist | Geist（待接入） |
| 图标 | Lucide（`stroke-width: 1.7`） | Ant Design Icons |
| 圆角 | 16 / 10 | 10 |
| 状态色 | §2.2 | §2.2 |

> 两端图标库不同（Lucide vs antd Icons）是既有事实；**不要求统一库，但要求同一端内不混用**，且描边/填充风格一致。

---

## 8. 页面覆盖

| 页面 | 文件 | 关键差异 |
|---|---|---|
| 用户端聊天主界面 | `pages/chat.md` | 流式输出、长会话、工具调用卡片、右栏面板 |
| 管理端用户/Agents 管理 | `pages/admin-users-agents.md` | 高密度表格、批量操作、抽屉表单 |

使用方式：

```
我在做 [页面名]。请先读 design-system/agent-platform/MASTER.md，
再检查 design-system/agent-platform/pages/[页面].md 是否存在；
存在则以页面文件为准，不存在则只用 Master。
```
