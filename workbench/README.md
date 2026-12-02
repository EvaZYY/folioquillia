# Folioquillia 角色工作台

在浏览器上传单人照，比较六款白底角色，写下局部调整要求，确认当前版本后生成并下载角色资产。六款画风可放大对比和单款改稿。首页展示虚构角色的画风、资产图片及六个循环 GIF 示例。三个模块各有独立 ZIP 下载；示例资产 ZIP 只含 PNG。选定角色后可单独制作六个动态表情。

需要支持内置图像生成且套餐内额度可用的 Codex CLI（用 ChatGPT 账号登录）、Python 3.10+ 和 Pillow。缺少 Pillow 时运行 `python -m pip install Pillow`。Windows 双击「启动工作台.cmd」，其他系统运行 `python studio.py`。在浏览器打开 http://127.0.0.1:8793 。运行期间保持启动窗口打开。

已验收的图片逐张显示，可查看完成数量与耗时。生成历史支持回看、下载当前已完成作品和删除本机项目。

工作台只监听本机。图像生成会把参考照片发送给你登录的 Codex。项目存储于用户目录 FolioquilliaProjects，包含输入、版本、运行记录与通过验收的 ZIP。网页内置的示例可直接查看。技能与配方许可见 skill/LICENSE、skill/NOTICE.md 与 skill/references/WARDROBE-LICENSE.txt。
