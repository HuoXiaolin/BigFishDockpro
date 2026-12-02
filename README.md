# 大肥鱼Dock · BigFishDockpro

大肥鱼Dock 是 **Windows 10 / 11 x64** 的桌面启动器和组件工具。可以从 Dock 快搜并启动应用，从任意收纳卡片查找桌面文件，也可以在灵动胶囊里查看资源读数、天气预警、AI 用量和日程。Windows 11 的开始菜单、搜索和通知可使用同套玻璃外观。

[下载发行版](https://github.com/HuoXiaolin/BigFishDockpro/releases) · [使用说明](使用说明.md) · [更新日志](CHANGELOG.md) · [问题反馈](https://github.com/HuoXiaolin/BigFishDockpro/issues)

![首次启动默认桌面，含空 Dock、收起的收纳卡片、灵动胶囊、每日图片、时钟的农历卡面和桌面频谱](docs/screenshots/readme-desktop.png)

*总图采用首次启动的默认主题和组件位置。以下截图来自隔离桌面上的实际应用界面，壁纸、地点、用量、文件和日程使用演示内容。*

## 下载与上手

| 版本 | 使用方式 |
| --- | --- |
| 安装版 | 运行 `BigFishDockpro-Setup-x64.exe`，按向导完成安装。 |
| 免安装单文件版 | 将 `BigFishDockpro.exe` 放在固定位置后运行，无需安装 Python。 |

1. 点击 Dock 的「＋」固定应用、文件或文件夹，也可直接拖入。文件和文件夹也能拖入桌面收纳卡片。
2. 右键 Dock 打开设置。在顶部搜索「穿透」「亮度」等具体功能，或点「组件设置」直达胶囊、卡片等组件的分页。
3. 快捷设置中的「全局层级」「全局穿透」「空闲淡化」均可切回「自定义」，继续使用各组件各自的设置。独立开启淡化的组件闲置 6 秒后变浅，默认淡化程度为 50%。
4. 更换电脑时，可在「数据与备份」导出配置。两种版本共用 `%APPDATA%\BigFishDock` 中的配置。

## Dock 与桌面收纳

启用鼠标穿透后，按住左 Alt 或右 Alt 可以临时点击或拖动 Dock、胶囊和桌面卡片，松开即恢复原来的穿透规则。「按住 Alt 临时解除鼠标穿透」默认开启，可在托盘右键的「系统外观 → 鼠标穿透」或「设置 → 全局显示与交互 → 桌面层级与鼠标穿透」切换。

Dock 支持分组、图标倒影、圆形图标、自动隐藏、窗口切换和统一搜索，也可保存多套布局。右键「应用批量管理」可批量添加或移除快捷入口。文件与文件夹沿用桌面卡片的系统图标，图片显示等比例缩略图。Dock 只保存快捷映射，移除入口后原文件和文件夹仍在原处。

打开「Dock 扩展 → 应用快搜」可在 Dock 显示放大镜按钮。点击后在屏幕中央浏览可启动应用，默认按名称每行八个，也可按最近安装排序。快搜也收录本机可用的控制面板、Windows 设置、任务管理器、设备管理器和磁盘管理等系统应用。输入「控制面板」或 `control.exe` 都能找到同一个入口。左键启动，右键可固定到 Dock、取消固定，并可按应用支持情况以管理员身份启动或打开安装位置。按 Esc 或切换到其他窗口可关闭快搜。

![应用快搜实际窗口，按名称排列的八列应用和模糊搜索框](docs/screenshots/readme-app-quick-search.png)

「设置 → Windows 界面 → 鼠标样式」可以预览、导入和应用静态或动态指针。本地交付的安装版和单文件便携版内置 11 套方案，包括 Bibata 琥珀、Bibata 冰白、Spirit、Tinted Glass、Future、Layan White、Phinger Light、W11 浅色、酷狗老皮、路飞和 GrokBot-Soft-Pointer。Dock 快捷设置和托盘右键菜单可在指针方案与系统默认之间循环切换。

桌面收纳可按应用、文件夹、文档、图片等分类。卡片可独立摆放、合并切页，或从原位收起为横栏、胶囊或圆球。在任意收纳卡片输入关键词，匹配项按所在卡片分组显示。文件仍保存在原位置，整理操作可撤销。

桌面组件默认自动适配背景。置顶且使用「动态透明」时，文字和徽标随下方窗口的明暗变化。拖动卡片后会按新位置更新，收起时也生效。置底或选用「仅壁纸」时，按卡片所在位置的壁纸和材质取色。

「Dock 外观」中的「自动配色优先考虑材质」默认开启。透明度高时根据控件下方的背景选字色，材质底色占主导时根据底色选字色。关闭该项后，自动配色始终参考背景。液态玻璃的上下缘透光、侧缘略暗，指针经过时高光随指针移动。Dock 的「拉伸鼓包」可调整图标下方圆弧的隆起幅度。

在「设置 → Dock 外观与停靠」可以预览和选择九套主题。「曜石铜边」搭配石墨缎面和暖铜细边，「青瓷釉面」使用浅青釉色和深绿描边，「落霞丝绒」在莓红绒面上铺开珊瑚色柔光。「整体外观」可将主题同步到桌面组件。

## 灵动胶囊

在「灵动胶囊设置 → 收起内容与顺序」勾选 CPU、内存、GPU、网速、磁盘读写或硬件传感器。资源可同时显示，也可单项轮换，默认每 6 秒切换一次。一项常驻。今日、本月和本年的累计用量归在独立的「流量统计」中。

「任务栏监控」可为每个指标固定设备或指定轮换范围。双显卡的占用率在 GPU 位轮换，FPS 位可轮换多块显示器的实测桌面更新帧率，也可固定一块屏。

「灵动胶囊设置 → 监控与媒体 → 读数名称」提供中文对照，可自定义任务栏和收起胶囊共用的英文短名。设备名后用一个字母表示指标，例如 CPU 的温度、功率、频率和风扇依次为 CPUT、CPUP、CPUC 和 CPUF。单路读数省略编号，多路同类读数用编号区分。任务栏的名称、数值和网速单位分别上下对齐。展开胶囊可查看中文硬件指标，以及今日、本月和本年的总流量与上传、下载明细。

在「显示顺序」把组件分配到靠左、中间、靠右三栏。中间栏以整个胶囊为基准居中。「尺寸与翻页」可分别开启各栏的自动翻页，也可以用滚轮手动翻页。「色块高度」控制方块和占用环的高度。资源读数的两行与日期时间上下对齐。Dock 与收起胶囊的日期和时间均使用粗体。

「尺寸与翻页 → 内容缩放」可在 70% 至 160% 之间调整文字、徽标、表情、小动物以及展开页。胶囊外框的宽度、高度有各自的设置。切换全屏应用再回到桌面时，任务栏监控会保留原来的位置、分页和采样状态。

Dock 和收起胶囊的时钟均为双行居中，上行日期、下行时间。可在「设置 → Dock 外观与停靠 → Dock 扩展」和「灵动胶囊设置 → 收起内容与顺序 → 日期与时间」分别选择秒数、星期、农历和节日。

在「设备状态提醒 → 键盘与设备状态」选择要看的状态，发生变化时图标展开为文字，5 秒后收回。桌面圆球收到邮件、日程或闹钟提醒时会舒展为短胶囊。开启「位置与吸附 → 贴边隐藏为光条」后，新提醒也能从光条滑出，5 秒后自动收回。贴边隐藏默认关闭。番茄钟页的「正计时与闹钟」可独立于专注倒计时运行。

收起时查看状态和提醒，展开后可切换资源、音乐、AI、流量、天气、新闻、番茄钟、日程和邮件。栏目可拖动排序或拆成桌面卡片，胶囊可固定到任务栏。内部卡片各有自己的功能色。资源总览用雾蓝，进程排行用淡紫，硬件用暖米，电脑状态用青绿。天气卡片随晴雨和晨昏变色。窄窗口自动改为单列。

在「材质与光环 → 光环配色」可以为胶囊单独选择频谱同款的炫彩主题，也可以指定单色，让一束光带着拖尾沿边缘移动。

胶囊和托盘可以各养一只小动物，可选小猫、小狗、小兔、小鸟和小企鹅。蓝背黄胸的小鸟持续振翅、上下飞动，小企鹅侧身朝右，头和肚子保持平稳，两脚轮流迈步，两侧鳍翅前后交替摆动。在同一档位下，所有小动物走完一轮的时间相同。自动速度随占用率变化，50% 为 48 帧/秒，100% 为 96 帧/秒。小鸟在低负载时保持每秒至少 8 帧。匀速有 24、48、96 帧/秒三档。胶囊在「灵动胶囊设置 → 表情与小动物」调整，托盘在「任务栏 → 托盘小动物」调整。两处可分别选择 CPU、内存、GPU、磁盘或网卡。悬停或单击任一小动物，可同时查看实时占用率和本次 Windows 开机时长。

托盘里的外设电量、小动物和 AI 额度都使用白底黑字、无边框的悬浮提示。把鼠标停在小动物上，可以分行查看监测指标、所选设备和本次开机时长。停在外设电量图标上，同一组的每台蓝牙或 2.4G 设备各占一行，显示设备名和电量。

收起胶囊和托盘中的 AI 额度环用彩色显示剩余额度，浅灰色显示本周期内今天已用的份额。托盘提示将账户、剩余额度、恢复时间和今日用量分行显示。

「灵动胶囊设置 → 资源与硬件」为胶囊、桌面资源卡和任务栏统一选择 GPU、网卡、磁盘和显示器。默认取最忙 GPU 和磁盘，网速默认汇总已连接网卡，也可选择最活跃网卡。可按实际接线指定 CPU、机箱风扇和水泵。显示器选择用于亮度和桌面更新帧率。「阈值与校准」可调整上传、下载、磁盘读写的变色阈值，以及功率、频率和转速的自动或手动上限。

农历卡片和收起胶囊共用离线节日表，涵盖 24 个节气、15 个农历节日和 20 个常见公历节日。母亲节、父亲节和感恩节按当年的星期计算。卡片用全名显示，遇到同日节庆可以切换查看。在「灵动胶囊设置 → 日程与计时 → 节气与节日提醒」分别勾选三类提醒。胶囊中的节日徽标按自己的间隔切换，与天气徽标使用相同的两行布局。上行显示简称，下行显示剩余天数，节庆当天显示「今天」。

国内天气预警优先查询中国气象局天气预报网，缺少本地公告时自动转查中央气象台。海上大风、雷电、台风、霾、道路结冰等预警各有图标，可展开查看说明、发布时间和来源。收起胶囊同步提醒。「天气与空气质量 → 预警显示时长」默认 8 小时，可调至 1–168 小时，已解除或已到期的公告会提前结束。

![灵动胶囊天气页，海岸区演示数据展示海上大风及道路结冰预警、七日预报和空气质量](docs/screenshots/readme-weather-detail.png)

- **监控与流量**显示 CPU、GPU、内存、网速、FPS 和硬件传感器读数。流量可按应用查看实时排行与历史。蓝牙及支持的 2.4G 外设共用电量显示，支持别名和诊断导出。
- **AI 用量**显示套餐、额度周期、恢复时间、Token 和费用。自定义用量接口支持 DeepSeek、Kimi、OpenRouter 和兼容网关的账户余额。Codex 重置卡下方显示本期订阅到期时间。账号未提供时，可点击填写本机时区的日期，后续读到官方日期后优先显示官方值。已开启的 AI 额度和蓝牙电量托盘图标会随可用数据出现或隐藏。
- **日程与专注**支持同步日程、倒数日、番茄钟和喝水提醒。提醒中的日程置顶，收起时优先显示提醒，日历同步标记日程与倒数日。
- **媒体与资讯**提供播放控制、歌词、频谱、天气和 RSS。每个订阅源都可独立开启或关闭。

<details>
<summary>查看 AI 用量与流量排行</summary>

![AI 用量演示，Codex 重置卡下方显示本期订阅到期时间](docs/screenshots/readme-ai-cost.png)

![流量统计与应用排行](docs/screenshots/readme-traffic-cards.png)

</details>

## 开始菜单与系统外观

Windows 11 的玻璃网格左侧按字母列出全部应用，底栏头像和账户名与列表对齐。右侧常规显示四列固定应用，空间不足时自动减少列数。搜索、系统快捷入口和电源集中在底栏右侧。放大镜打开与开始菜单同尺寸的 Windows 原生搜索，保留推荐和单列匹配结果。账户和电源菜单沿按钮弹出，并跟随当前材质与配色。

快速设置、媒体控制、通知和日历保留系统位置。外观可跟随 Dock、跟随系统或自定义，也可恢复系统默认开始菜单。详见[系统面板外观](docs/系统面板外观.md)。

## 每日图片与桌面组件

在「设置 → 图片、频谱与水印 → 桌面文字水印」自定义文字、颜色、字号、角度、密度和不透明度。可在主屏上、下、左、右或居中显示一处，也可在各屏幕平铺。桌面置底和窗口置顶均支持鼠标穿透，托盘右键菜单与 Dock 快捷设置可随时开关水印。

每日图片支持浏览必应图片、查看故事、下载原图、设为壁纸和轮播本地图片。断网时继续显示上一次成功读取的图片和说明，恢复连接后自动更新。下载原图可自选位置，设为壁纸会保存到当前用户的图片文件夹。

![每日图片卡片及浏览、下载、设为壁纸控件，使用演示素材](docs/screenshots/readme-daily-picture.png)

- **便签与闪念**支持标签页、清单、文字格式和纸张材质。
- **时钟与日历**支持月历、表盘、倒数日与工作进度。时钟翻面可看农历卡片。个人倒计时、发薪日或生日可勾选「日历」，与节日并排显示，并参加收起胶囊的节日轮换。24 个节气、12 个农历节日和 8 个公历节日各配两幅彩绘、四段诗谚，其余节日沿用当季插画。

- **桌面频谱**随系统音频显示线条、柱形、圆环、镜像或点阵。
- **原生卡片**通过编辑器或 JSON 组合文字、图片、本地数据和在线内容。

![桌面农历卡片，显示农历日期、节气和节日倒数](docs/screenshots/readme-calendar-almanac.png)

<details>
<summary>查看时钟、日历和便签</summary>

![时钟与日历组件](docs/screenshots/readme-clocks.png)

![玻璃便签窗口，含三个演示标签页和阅读摘记](docs/screenshots/readme-notes.png)

</details>

## 运行要求与数据

- **基础运行**：Windows 10 / 11 x64，发行包自带 Python 与 Qt 运行文件。
- **AI 与音乐**使用系统安装的 .NET 10 Desktop Runtime x64。账号、额度周期和费用取自对应数据源。[微软运行库下载](https://dotnet.microsoft.com/en-us/download/dotnet/10.0)
- **硬件传感器**：部分读数需要 PawnIO。安装版和免安装版首次发现缺少驱动时，会按当前权限在后台尝试安装一次；失败时说明用途和来源，并提供官方安装包的手动安装入口。读数范围取决于硬件与驱动。
- **任务栏外观**：Windows 11 可使用内置离线包安装 TranslucentTB；Windows 10 使用应用内置后端。
- **流量与外设**：按应用采集需要 Windows ETW 权限，历史从启用时开始记录；2.4G 电量需要匹配设备协议，诊断文件不等同于已完成适配。

导出的配置可能含个人路径、便签及接入设置。截图的演示内容及素材来源见[演示素材来源](docs/demo-assets/README.md)。

## 使用文档

| 想了解什么 | 文档 |
| --- | --- |
| 从哪里开始、如何更新 | [使用说明](使用说明.md) · [运行与更新](docs/运行模式与更新.md) |
| Dock、收纳和主题 | [Dock 快捷设置](docs/Dock快捷设置与倒影.md) · [桌面收纳](docs/桌面收纳面板.md) · [查找与整理](docs/查找整理与主题.md) |
| 资源、AI、音乐和日程接入 | [灵动胶囊与媒体](docs/资源胶囊与媒体.md) |
| 蓝牙与 2.4G 外设适配 | [2.4G 诊断、报文采集与配置导入](docs/2.4G外设适配.md) |
| 便签、时钟与自定义卡片 | [便签](docs/便签卡片.md) · [时钟与工作进度](docs/时钟设计与工作进度.md) · [原生卡片配置](docs/原生卡片配置.md) |
| 窗口尺寸、显示与性能 | [尺寸适配](docs/卡片尺寸与界面适配.md) · [资源与内存验证](docs/资源与内存优化验证.md) |

## 开发与构建

项目使用 **Python / PyQt5**，部分数据采集由 C# 辅助进程完成。在 Windows PowerShell 中执行：

```powershell
./bootstrap.ps1
./build.ps1
```

工具链配置、隔离验证和交付流程见[项目说明](docs/项目说明.md)；模块入口见[源码结构](docs/源码结构.md)。版本改动见[更新日志](CHANGELOG.md)及[历史记录](CHANGELOG_HISTORY.md)。

## 开源许可与致谢

项目源码采用 [GPL-3.0-only](LICENSE)。原 iOS-style-Dock 的 [MIT 版权与许可声明](licenses/iOS-style-Dock-MIT.txt) 随项目保留。设计参考、源码复用、运行时调用和素材许可见[第三方授权与来源](licenses/第三方授权与来源.md)及[第三方声明](licenses/THIRD-PARTY-NOTICES.md)。

<details>
<summary>参考项目与素材来源</summary>

| 项目 | 用途 |
| --- | --- |
| [iOS-style-Dock](https://github.com/WKaleXD/iOS-style-Dock) | Dock 代码与交互，保留原 MIT 声明。 |
| [FullWidget](https://github.com/hmgvibe/FullWidget) | 天气、媒体与可编辑组件的设计参考。 |
| [BrimDeck](https://github.com/MoFeng2223/BrimDeck) | 复用 AI 与音乐数据连接代码；界面采用本应用的 Qt 实现。源码固定版本见 [PIN](references/BrimDeck-PIN.json)，保留 [Apache-2.0 许可](licenses/BrimDeck-Apache-2.0.txt)与[第三方声明](licenses/BrimDeck-ThirdPartyNotices.txt)。 |
| [OpenQuota](https://github.com/deviffyy/OpenQuota) | 用量统计与额度托盘的设计参考，[固定版本](references/OpenQuota-PIN.json)及 [MIT 声明](licenses/OpenQuota-MIT.txt)。 |
| [Magpie](https://github.com/yetone/magpie) | 用量热力图的设计参考，可选调用本机的只读用量导出。 |
| [LobeHub Icons](https://github.com/lobehub/lobe-icons) | AI 供应商图标，[MIT 与素材来源](licenses/LobeHub-Icons-MIT.txt)。 |
| [Wisland](https://github.com/AsamiAkito/wisland) | 液态形状、弹簧与表情代码适配，[固定版本](references/Wisland-PIN.json)及 [MIT 声明](licenses/Wisland-MIT.txt)。 |
| [Uiverse · SelfMadeSystem](https://uiverse.io/SelfMadeSystem/pretty-treefrog-77) | 启动动画的流动描边参考。 |
| [Freesound](licenses/THIRD-PARTY-NOTICES.md#natural-reminder-sounds) | 自然提醒音录音与 CC0 许可。 |
| [BlueGauge](https://github.com/iKineticate/BlueGauge) | 蓝牙电量与托盘的功能参考。 |
| [HaloBattery](https://github.com/HeyOkay/HaloBattery) · [ChargeDock](https://github.com/SgZincanya/ChargeDock) | 2.4G 电量协议及接收器兼容信息参考。 |
| [LiteMonitor](https://github.com/Diorser/LiteMonitor) | 硬件读数、风扇转速分类与任务栏监控参考。[上游许可声明](https://github.com/Diorser/LiteMonitor#readme) |
| [grok-icon-study](https://github.com/blessonism/grok-icon-study) | GrokBot-Soft-Pointer 成品说明所列的衍生素材来源。[原版学习用途与再分发声明](https://github.com/blessonism/grok-icon-study/blob/b7e6cd48db4eeba13271c653c38e1ad0f48037b4/README.md#免责声明) |
| [PresentMon](https://github.com/GameTechDev/PresentMon) | 读取实际呈现帧并计算 FPS，[许可](licenses/PresentMon-LICENSE.txt)。 |
| [PawnIO](https://github.com/namazso/PawnIO) · [PawnIO Modules](https://github.com/namazso/PawnIO.Modules) | 支持的 CPU 温度与功率读取，[许可与说明](licenses/PawnIO-Modules-NOTICE.txt)。 |
| [TranslucentTB](https://github.com/TranslucentTB/TranslucentTB) | Windows 11 任务栏外观后端，[许可](licenses/TranslucentTB-LICENSE.txt)。 |
| [Windows 11 XAML Stylers](https://github.com/ramensoftware/windhawk-mods) | 原生系统面板的控件匹配与还原；本应用独立管理后端，[固定源码](references/ShellStyler/PIN.json)和 [GPL v3 许可](licenses/ShellStyler-GPL-3.0.txt)。 |

</details>

## 支持项目

欢迎通过[问题反馈](https://github.com/HuoXiaolin/BigFishDockpro/issues)、功能建议或分享项目支持维护。赞助完全自愿，用于开发工具、AI Token 与日常维护开销。

| 支付宝 | 微信支付 |
| :---: | :---: |
| <img src="docs/support/1792721754330.jpg" alt="支付宝赞助收款码" width="200"> | <img src="docs/support/mm_facetoface_collect_qrcode_1792721782311.png" alt="微信赞助收款码" width="200"> |
