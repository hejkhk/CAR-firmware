# 固件下载与更新

当前候选包版本：**2026120301**；尚未实机验收。

## PC上位机升级

用 F407 板载 USB 连接上位机（WiFi 不支持烧录）。打开 OTA 文件夹，选择对应目标的 *_OTA.bin。上位机会自动识别目标和版本；先读取设备当前版本，再确认烧录，不手填版本号。

## ST-Link首次安装

STLink内的*_FIRST_INSTALL.hex用于首次安装完整Bootloader+应用；*_BOOT.hex只含Bootloader。不要把HEX当作PC升级文件。

OTA与STLink各有自己的SHA256.json；根SHA256.json覆盖全部交付文件。BUILD_MANIFEST.json原样保留构建源指纹。内部F407Project/Bootloader/release是构建输出，日常只使用本文件夹。重新构建会自动刷新本目录，不删除未知资料。

本说明不是第二份系统交接；完整项目说明见../交接文档.md。
