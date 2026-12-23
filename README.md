# Karin Studio — Blender 角色动画工作台（v0.2.0）

Karin Anim Assistant v0.2.0：默认空壳的 Blender 插件 + 5 个角色项目（角色卡 → 参数 → `Run` 动作 → 单 clip GLB 导出）。

角色：Karin、Azuki、Cornet、Kikyo_PB、Siska_v1；12 件服装的配置与固定点/碰撞体已写入项目清单。

## 目录

| 路径 | 内容 |
|---|---|
| `karin_studio/addons/karin_anim_assistant/` | Blender 插件源码（v0.2.0） |
| `karin_studio/projects/<id>/` | 5 个自包含角色工程：`.blend`、`STUDIO_PROJECT.json`、`params.json`、`export/`（贴图、角色卡、`<id>_run.glb`） |
| `karin_studio/tools/` | 构建/校验/测试脚本 |
| `角色卡/` | 5 张纯文字角色卡 |
| `Karin_studio.blend` | 原始 Karin 控制绑定工程（重建 `karin` 项目用） |
| `karin_studio/README.md` | 插件设计与面板操作说明 |

## 安装

1. 把 `karin_studio/addons/karin_anim_assistant` 整个目录复制到 Blender 的插件目录（例：Blender 5.3 的 `%APPDATA%\Blender Foundation\Blender\5.3\scripts\addons\`），或打包为 zip 后用 Blender 的 Install from Disk。
2. 在 Blender 首选项启用 **Karin Anim Assistant**。
3. 3D 视图按 N → **Karin** 面板 → **打开项目**，选择 `karin_studio/projects/<id>/<id>.blend`。

未打开项目时插件保持空壳，不显示骨架/动作/服装信息。

## 测试

```powershell
# 纯逻辑自检（不依赖布料扩展）
blender --background --python karin_studio/tools/test_studio_shell.py

# 5 个项目清单/参数/Run/材质检查
blender --background --python-exit-code 1 --python karin_studio/tools/verify_projects.py

# 面板操作符：读取 → 动作调参 → 生成 → 导出 GLB
$env:KARIN_TEST_NO_CLOTH='1'
blender --background --python-exit-code 1 --python karin_studio/tools/test_ui_ops_blender.py

# 新环境拷贝自包含检查
blender --background --python-exit-code 1 --python karin_studio/tools/test_fresh_env_blender.py
```

测试环境：Blender 5.3.1 + 自带 Python 3.13。

## 已知边界

- **布料解算**：插件中的“模拟并烘焙当前服装 / 穿模调参”依赖外部 NeDO 插件（`bl_ext.user_default.nedo_sim`）。本仓库不包含该扩展，未安装时这些按钮不可用；动作参数、角色卡、动作生成、调参与 GLB 导出不受影响。
- `build_projects.py` 重建 5 个项目需要外部 `packs_batch` 与已蒙皮的 `ready_all` 源 GLB（不在本仓库内），路径可由环境变量 `KARIN_PACKS` / `KARIN_SOURCES` 指定；`karin` 还会用到仓库内的 `Karin_studio.blend`。
- `Run` 是当前唯一的动作生成类型；角色卡为纯文字，默认不写数字。
