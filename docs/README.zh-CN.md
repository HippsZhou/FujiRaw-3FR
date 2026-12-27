# RAW Bridge 使用说明

[下载 Windows x64 版](https://github.com/HippsZhou/FujiRaw-3FR/releases/download/v3.2-beta/RAW-Bridge-v3.2-beta-Windows-x64.exe) · [历史版本](https://github.com/HippsZhou/FujiRaw-3FR/releases) · [源码构建](BUILD.md)

RAW Bridge 可将富士 RAF 和索尼 ARW 转换为 3FR，供 Phocus 后续显影。请保留原片。当前版本为未签名的 Windows 便携测试版。

| 相机 | 转换模式 |
| --- | --- |
| GFX 50R、50S、50S II | X1D（推荐）或 X1D II |
| GFX 100、100S、100 II、100S II、100RF | 自动匹配 X2D II |
| 索尼 α7CR、α7R V | 实验性支持，自动匹配 X2D II |

1. 拖入全尺寸单帧原片。支持混合批次，索尼限 9504 × 6336。导入文件夹时只读取当前层级。成功导入会替换原列表。
2. 选择输出文件夹，默认放在第一张原片所在目录的 `3FR` 子文件夹。混合批次的模式选项只影响 GFX 50 系列。
3. 按需勾选镜头矫正，程序会利用原片内嵌数据处理暗角、畸变和横向色差。参数不足时仍转换并标明未矫正。开关状态会保留。
4. 用 Phocus 打开 3FR，建议先关闭“调整”中的“镜头校准”，避免对文件名带 `_LC` 的照片重复矫正。

## 使用限制

- 3FR 中的相机身份由程序写入，富士镜头可能显示为近似的 XCD 型号。请以原片为准。
- 富士 50 系列共用 50R 标定，100 系列共用 100RF 标定。索尼两款共用 α7CR 标定和固定的 +0.75 EV 补偿。
- 相机响应匹配属于近似校准，最终显影由 Phocus 完成。机内裁切、像素位移和部分压缩组合尚未逐一验证。
- [MIT 许可](../LICENSE)适用于项目原创代码和文档。源码构建另需从已发布的 Windows 版准备三个相机模板，详见[构建指南](BUILD.md)。

本项目由 HippsZ 独立开发，与富士、索尼和哈苏无官方关联。
