# Penless Chart

Penless Chart 是一款在 Mac 和 Windows 上离线使用的病案单排版工具。粘贴正文，选择手写字体和纸张模板，即可预览并导出可打印的 PDF。内置 7 套手写字体，默认使用 Caveat。排版、字体和项目文件都保存在本机。

## 快速开始

1. 从 [Releases](https://github.com/heihaheihaha/penless-chart/releases) 下载 `penless-chart-v0.2.6-offline-python312.zip`，完整解压到桌面、文档或其他可写目录。
2. Mac 双击 `start-mac.command`，Windows 双击 `start-windows.cmd`。
3. 如果弹出 Python 下载提示，Mac 点「下载」，Windows 点「是」。等待工作台自动在浏览器打开。

支持 Mac Apple Silicon 和可运行 x64 应用的 64 位 Windows。启动脚本会优先使用合适的 Python 3.12.x。需要下载时，它会联网获取便携 Python 并校验文件，然后放入解压目录的 `.runtime`。应用依赖随 ZIP 提供，首次从包内安装到独立的 `.venv`，后续启动直接使用。已有适用 Python 时，首次启动也可以离线完成。

## 排版和打印

1. 新项目会自动在页面顶部预览 `I solemnly swear that I am up to no good.`，使用 Caveat 和内置的「原病案单 · A4 重绘版」。已有草稿会保留正文和模板选择，并自动预览已保存的正文。
2. 在预览下方替换正文，点击「更新预览」查看换行和分页。「可选栏位」中的姓名等信息可留空。当前字体的缺字在预览中用红框标出，导出 PDF 时在原位留白。
3. 选择打印模式，导出 PDF。打印时选正确纸型，并在打印对话框选择 **实际大小／100%**。

| 打印模式 | PDF 内容 |
| --- | --- |
| 白纸打印 | 病案单模板和文字 |
| 预印纸套印 | 仅文字 |

**预印纸首次试打**可先下载四点定位页，使用实际要用的打印机、纸盒和进纸方向打印。四点整体偏移时，按毫米调整横向和纵向位置。上下或左右偏差不一致时，核对纸型和打印缩放，再用九点扫描校准。换打印机或进纸条件后，先试打一张确认。操作见 [纸张模板与校准](docs/paper-calibration.md)。

校准使用默认打印机。「Scan 3 四点定位」保留了之前预印纸试打的结果，待复打验证。它适用于当时的打印设置。正式套印前可下载 100% 定位页，按实际大小试打。

## 使用自己的字体

1. 点击顶栏「创建个人字体」，填写字体名称并创建。也可以直接导入已有的 TrueType 字体。
2. 生成并下载字表，按实际大小打印，用黑色笔沿基线填写。把每页扫描为 PNG 或 JPEG，上传并识别。浏览识别结果，可点选需要跳过的字形，再批量导入。
3. 在「手写补字与字形调整」里，可直接用画板补字，也可以点选样句里的字符调整大小、基线和左右字距。点击「使用此字体排版」返回原正文并更新预览。

## 项目数据和退出

点击「新建项目」并输入名称即可开始排版。项目、字体、模板和定位配置都在解压目录的 `data/`。备份时可复制这个目录。

要清理本应用，先从工作台点击「退出应用」，再删除整个解压目录。该目录内的项目数据、虚拟环境和下载的 Python 会一起删除。

升级时可把旧解压目录的 `data/` 复制到新版目录。若从 v0.2.1 升级，可把旧版数据复制到新版解压目录的 `data/`。旧版在 Mac 使用 `~/Library/Application Support/PenlessChart`，在 Windows 使用 `%LOCALAPPDATA%\PenlessChart`。

## 从源码启动

在 Python 3.12 虚拟环境中运行以下命令。源码安装使用 Git 获取固定提交的 Penpad。

```bash
python -m pip install "penpad @ git+https://github.com/felipefrf/penpad@1c10dfbc81dcc3835e8f836870d87c09747e58d9"
python -m pip install .
penless-chart --data-dir ./data
```

开发测试使用 `python -m unittest discover -s tests`。离线 ZIP 的 `licenses/` 随附字体和依赖的许可文件。[第三方组件](THIRD_PARTY_NOTICES.md)
