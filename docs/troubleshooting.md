# 故障排查（Troubleshooting）

## 1. 连接失败（退出码 1）

1. 确认模拟器已启动：`adb devices` 能看到 `127.0.0.1:16416 device`；
2. 检查 `config.json` 的 `adb_path`（adb 可执行文件）与 `adb_serial` 是否与当前实例一致；
3. 若 `mumu_manager` 已配置但仍无法连接，可能是实例卡死：用 MuMuManager 重启实例后重试；
4. 检查 `.venv` 依赖是否完整：`.venv\Scripts\python -c "import maa, PIL, numpy"`。

## 2. App 状态异常 / 准备失败（退出码 3）

- `logs/shots/` 中 `run_prepared` / `campus_prepared` / `campus_prepare_failed` 截图可看到当时页面；
- 健行校园冷启动可能恢复到「活动与赛事」等非首页页面，`flow.prepare_campus` 会自动尝试「放弃未结束记录 → 首页 → 继续征程」；若仍失败，手动把 App 打开到校园跑页后重试；
- RunSimulation 若不在「准备跑步」或路线不是「标准」，`RunPrepare` 会尝试切换；失败时检查是否有系统权限弹窗遮挡。

## 3. 认不到距离/配速（日志频繁「未识别到距离」）

1. 查看 `logs/shots/` 最近截图，确认校园跑页显示「总距离(公里)」「平均配速」；
2. 确认分辨率/布局未变（MuMu 实例分辨率变化会影响 OCR 坐标与点击）；
3. 确认 `assets/resource/model/ocr/` 下 `det.onnx` / `rec.onnx` / `keys.txt` 存在；
4. 若 OCR 偶发失败属正常，脚本会沿用最近 60 秒内有效配速；持续失败则按退出码 2 处理。

## 4. 结束/结算失败（退出码 2/3）

- 查看 `finish` / `finish_retry` / `finish_ui_fallback` / `stop` 截图，确认「结束」「确定结束」按钮未被弹窗遮挡；
- 「结束」「确定结束」默认按控件精确点击（失败重试 2 次、每次等待 5 秒）：先取 uiautomator 控件 bounds 中心；实测 MuMu/Android 15 的 Compose 页面里这两个底部按钮 bounds 常是 `[0,0][0,0]`，此时改用 OCR 文字框换算出的设备坐标（日志会打印「OCR 文字框中心」或「uiautomator 容器」）。日志出现「uiautomator 层级不是目标 App」说明前台不是校园跑（多虚拟屏），会直接走 OCR；
- `uiautomator dump` 在 MuMu 上常出现「文件已写出但进程以 139 退出」，脚本只认导出的 XML、不看返回码，属已知现象；
- 脚本对结束结算与停止关闭各重试一次，并检测结算页（我的数据/上传成功等）后按成功处理；
- 若已产生跑步记录但结算失败，请先到 App 内手动处理，避免重复提交。

## 4.1 冷启动未就绪（退出码 3）

- 现象：日志出现「RunSimulation 在 N 秒内未就绪（…）」「RunSimulation 冷启动后仍未就绪」，保存 `run_not_ready` 截图。
- 处理：
  1. 打开 RunSimulation 看设备页：需要显示「设备已连接」而不是「设备未连接」；提示「请先启用 RUN 模块 / 请在 KernelSU 授予 RunSimulation Root 权限」时先修模块与授权；
  2. 确认「计步已启动」或「已就绪，可以开始跑步」可见；若刚冷启动较慢，可把 `run_ready_timeout_seconds` 调到 90；
  3. 若界面文案与内置标记差异较大，日志里的「未识别到就绪标记或开始跑步按钮」可配合 `logs/shots/run_not_ready_*.png` 判断。

## 4.2 计步后端异常中止（退出码 2）

- 现象：日志出现「巡检：RunSimulation 出现「运行异常」/「计步后端已停止」」→「立即中止本次并标记无效」，保存 `run_abnormal` 截图并发送 `progress_anomaly` 告警。
- 说明：这类提示意味着计步后端/联合跑步已停止，继续等下去只会拿到无效记录，所以脚本立即中止（不再等 20 分钟上限）。
- 处理：检查 RunSimulation 设备页与 KernelSU 模块状态、必要时重启实例后重跑；确认本次未产生半截记录再重新开始。

## 4.3 启动被遮罩弹窗挡住

- 现象：登录检测判成「暂未识别到登录页或已登录页面」，`campus_prepared` 截图里看到「待上传记录 / 继续征程 / 更新」弹窗。
- 说明：脚本会在登录判定前调用 `dismiss_campus_masks`，只点「稍后 / 取消 / 关闭」这类安全按钮（不会点「立即更新 / 立即上传」），并在重开 App 时再次清理。
- 若弹窗没有安全按钮、只能选「立即更新」等，脚本会按返回键尝试关闭；仍未关闭时请手动处理后重试。

## 5. 路径/虚拟环境问题

- 移动项目目录或换机后：删除 `.venv` 重新创建（`python -m venv .venv` + `pip install -r requirements.txt`）；
- 出现 `pyvenv.cfg` 指向旧路径时按上条重建；
- 修改 `config.json` 后无需改代码；配置校验失败会返回退出码 1 并提示缺失项。

## 登录页 / 未登录（退出码 3）

- 现象：流程开始后日志提示「登录检测：健行校园未登录」或「自动登录失败」，并保存 `campus_login_required` / `campus_login_failed` 截图。
- 处理：
  1. 确认 `campus.login.username/password` 或环境变量 `MAA_CAMPUS_USERNAME` / `MAA_CAMPUS_PASSWORD` 正确；
  2. 多模拟器使用不同账号时，确认对应实例的 `instances[].login` 或实例级环境变量（如 `MAA_CAMPUS_USERNAME_MUMU_2`）正确；
  3. 若登录页顶部的学校不是目标学校（例如退出登录后回到「怀化学院」），确认 `campus.school` 配置正确，脚本会自动切换学校；
  4. 若账号需要验证码/短信/首次改密，自动登录会失败，请手动在 MuMu 中完成登录；
  5. 确认学校选择为「湖南高速铁路职业技术学院」；
  6. 确认能看到首页或校园跑页后再运行。
- 说明：脚本不会记录密码；`config.json` 已被 `.gitignore` 忽略，不要提交真实账号密码。

### 退出登录 / 换账号

```powershell
# 退出指定模拟器的健行校园登录（我的 → 退出登录）
.venv\Scripts\python.exe run.py --logout --instance mumu-1
```

- 成功后回到「欢迎登录健行校园」引导页；已处于未登录状态时直接返回成功（可重复执行）；
- 退出后再正常执行，脚本会用该实例配置的账号自动登录；
- 退出码：`0` 成功；`1` 模拟器/控制器失败或多实例未指定 `--instance`；`3` 未能找到「我的/退出登录」或未回到登录页；`5` 该实例正在运行。

## 6. 收集信息提交 Issue

请提供（脱敏后）：

- 退出码、`logs/run_YYYYMMDD.log` 相关片段；
- `logs/shots/` 对应阶段截图（不要包含账号/个人隐私）；
- 环境：Windows 版本、Python 版本、MuMu 版本/实例、`adb_serial`；
- 复现步骤与是否可稳定复现。
