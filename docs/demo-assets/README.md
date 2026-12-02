# README 演示素材

README 总图使用全新临时配置启动应用，加载随包提供的首次启动预设。在独立 Windows 桌面上按实际窗口位置截取本应用的可见控件，放在原创演示壁纸上。空 Dock 使用产品自带的中键与 Alt 操作提示。

功能截图同样来自实际打开的 Qt 窗口。应用快搜使用预先选定的公开应用图标和 Windows 自带工具，天气使用虚构地点和预警，AI 日期、用量、流量、文件和便签均为演示数据。总图中的每日图片选自项目自带的节气插画。

应用图标用于说明 Dock 和应用管理的显示效果，不代表预装、捆绑或官方合作。相关名称、图标与商标归各权利人所有，使用时应遵守各项目的许可和品牌规范。

| 应用 | 图标来源 |
| :--- | :--- |
| Firefox | [官方公开素材](https://raw.githubusercontent.com/mozilla/gecko-dev/master/browser/branding/official/default128.png) |
| Visual Studio Code | [官方公开素材](https://code.visualstudio.com/assets/branding/code-stable.png) |
| VLC | [官方公开素材](https://raw.githubusercontent.com/videolan/vlc/master/share/icons/256x256/vlc.png) |
| 7-Zip | [官方公开素材](https://raw.githubusercontent.com/ip7z/7zip/main/CPP/7zip/UI/FileManager/7zipLogo.ico) |
| Telegram | [官方公开素材](https://raw.githubusercontent.com/telegramdesktop/tdesktop/dev/Telegram/Resources/art/icon256.png) |
| KeePassXC | [官方公开素材](https://raw.githubusercontent.com/keepassxreboot/keepassxc/develop/share/icons/application/256x256/apps/keepassxc.png) |
| Git | [官方公开素材](https://git-scm.com/images/logos/downloads/Git-Icon-1788C.png) |
| Python | [官方公开素材](https://raw.githubusercontent.com/python/cpython/main/PC/icons/python.ico) |

VS Code 图标参照 [官方品牌规范](https://code.visualstudio.com/brand)。下载信息见 [icons.json](icons.json)。

生成脚本分为[首次启动桌面总图](../../tools/render_readme_overview.py)和[功能截图](../../tools/render_readme_gallery.py)。两者通过项目的隔离桌面测试启动器运行，截图只取本应用控件。
