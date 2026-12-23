# Karin Anim Assistant v0.2.0 — 项目化动画 / 布料工作台

本插件默认是**空壳**：刚启用时没有骨架、没有动作、没有参数、没有布料配置。只有打开一个带 `STUDIO_PROJECT.json` 的角色项目 `.blend`（或点面板的“打开项目”）之后，面板才从项目清单和参数文件里读出骨架、动作参数、角色卡、服装与布料配置。

## 核心原则

| 内容 | 存放位置 |
|---|---|
| 角色工程 | `karin_studio/projects/<id>/<id>.blend`（内嵌 `STUDIO_PROJECT.json` 文本块，磁盘同目录也有一份 JSON 副本） |
| 动作/布料参数（唯一真源） | `karin_studio/projects/<id>/params.json`（打开/生成/调参/布料修改后都写回该文件；`.blend` 不再保存参数副本） |
| 角色卡 | 工程内 `projects/<id>/export/card/<Name>.md`（由根目录 `角色卡/<Name>.md` 复制），**纯文字描述、不写数字**；AI 从文字里按角色定位生成动作参数，服装部分在动作生成前读取 |
| 运行时导出 | `projects/<id>/export/<id>_run.glb`（只含当前动作 `Run` 一个 clip） |
| 纹理素材 | `projects/<id>/export/textures/`（图像打包进 `.blend`，同时保留相对路径 `//export/textures/<file>`，整个工程目录可单独拷走打开；重建材质时清掉源 GLB 带的错误白色自发光，四个 BLEND 包的贴图 Alpha 接入 Principled） |

项目清单（`STUDIO_PROJECT.json`）字段：`schema=karin-studio/project-v2`、`id/name`、`character_card`、`params_file`、`rig`（armature 名、有无控制绑定）、`metrics`（腿长/臂长/髋高，米制×armature 缩放）、`roles`（21 个人形骨骼映射：17 必需 + 4 可选）、`actions.clips`、`garments`（多件服装数组）、`secondary`（次级运动骨骼列表）。

每个 `garments[i]` 描述一件服装：`name`、`kind`、`source_object`（原蒙皮网格）、`cloth_object`（NeDO 模拟副本 `<name>_cloth`）、`pin_group`、`pin_target`、`pin_mode`、`colliders[]`、`template`（布料模板名）。面板里的“服装”下拉框切换当前服装，布料滑块与“穿模调参”只作用于当前选中的服装。Karin 的 `skirt_cloth` 沿用原固定点（225 个 `Support` 硬固定到 `body_2`）和碰撞体；其余角色/服装在构建时自动按权重/边界生成固定点。

## 角色卡 → 参数 → 动作

1. 角色卡（`角色卡/Azuki.md` 等）只写文字：定位、躯干、部件、脸模、服装及动作设计描述（设计内容/躯干运动/部件运动/脸模运动/服装材质分析）。
2. `params.py` 按关键词把角色定位/服装类型映射成一套初始参数默认值（例如元气街头猫娘 → 14 帧、duty 0.40、步幅比 0.90、抬脚比 0.28、摆臂比 0.55、前倾 9°），再按实测腿长/臂长换算成米制步幅、抬脚、摆臂。
3. `motion_engine.py` 是纯 Python 步态采样 + 指标评估器：闭环检测、支撑脚滑移、支撑高度、摆动幅度、膝/肘超伸、步幅误差、节奏等；`tune_motion(mode="ai"|"manual", rounds)` 随机扰动可调参数（每个参数带 `min/max/step/tunable`），AI 模式达到指标或两轮无改善即停，手动模式严格跑指定轮数；最佳参数写回 `params.json`。
4. `blender_motion.py` 读 `params.json` → 生成/覆盖 `Run` Action（24fps，闭环首尾一致；四元数关键帧），并处理不同 armature 缩放（Siska 为 0.01）与长腿/短腿的接地约束（reach-aware 髋部下沉）。`generate_action` 会把滑块先写回参数文件再重建动作。

## 面板操作（N 侧栏 → Karin）

- 打开项目：`mo_studio.open_project` 选 `.blend`；`mo_studio.load_current` 重新读取清单与 `params.json` 并激活当前动作。生成/调参前会校验证件角色卡存在且非空。
- 动作参数：`frames/fps/duty/step_ratio/lift_ratio/arm_swing_ratio/hip_bob_m/stance_sink_m/torso_twist_deg/lean_deg/hip_yaw_deg/hip_roll_deg/arm_out/arm_drop/reach_ratio/secondary_scale`；点 **生成 / 刷新动作**。
- 动作调参：模式 `AI 自动` / `人工轮数`，轮数输入框，点 **动作协调性调参**；结果显示在面板，完整 history 存 `scene["karin_last_motion_report"]`。
- 服装布料：选择服装 → 参数 `density/tri_ke/tri_ka/edge_ke/friction/cloth_friction/substeps/iterations/body_contact_radius/settle_steps/preserve_rest_angles`；**模拟并烘焙当前服装**（NeDO 解算 + 形态键烘焙）；**穿模调参** 使用同一模式与轮数设置，按 `max_penetration_mm / max_stretch_ratio / max_pin_drift_mm` 指标迭代该服装参数，最佳参数写回 `params.json` 并烘焙。两个耗时按钮都以模态执行：每帧通过 NeDO `begin_frame_async()` 提交到 `nedo_worker` 工作线程解算，模态定时器（0.06s）用 `poll_frame_async()` 轮询；解算期间进度/状态栏显示 `阶段 · 解算中 已完成/总数`，主线程保持响应，`ESC` 会 `cancel_async(wait=False)` 并清理 `karin_cloth_running` 等临时状态；NeDO `initialize`、测量与形态键烘焙仍在主线程同步执行（耗时取决于模型与帧数）。无头脚本里 `bpy.ops.mo_studio.bake_cloth()`（默认 EXEC）或 `cloth_run.simulate_steps(async_frames=False)` 仍走同步路径。
- 导出当前项目 GLB：只导出当前激活动作，路径 `projects/<id>/export/<id>_run.glb`。

注意：目前动作生成器只实现 `Run`（角色卡模板也只有跑步一项）；其他动作（Walk 等）在项目里是没有的，后续可沿用同一参数文件结构扩展。

## 5 个角色项目

| id | 项目 | 服装（NeDO 可调） | Run 帧数 | 导出 |
|---|---|---|---|---|
| karin | `projects/karin/karin.blend` | skirt, pullover | 16 | `projects/karin/export/karin_run.glb` |
| azuki | `projects/azuki/azuki.blend` | hoodie, armwarmers | 14 | `projects/azuki/export/azuki_run.glb` |
| cornet | `projects/cornet/cornet.blend` | gown, dress | 14 | `projects/cornet/export/cornet_run.glb` |
| kikyo_pb | `projects/kikyo_pb/kikyo_pb.blend` | coat, skirt, blouse | 16 | `projects/kikyo_pb/export/kikyo_pb_run.glb` |
| siska_v1 | `projects/siska_v1/siska_v1.blend` | skirt, sleeves, cape | 14 | `projects/siska_v1/export/siska_v1_run.glb` |

每个项目含：角色模型、骨架（含 Karin 控制骨）、原蒙皮服装、`*_cloth` 模拟副本（默认隐藏）、`Run` 动作、每件服装的固定点与碰撞体、自动生成的角色专属次级运动骨骼（耳/尾/发/缎带等，最多 56 根）以及 `STUDIO_PROJECT.json` / `params.json`。

## 命令行工具（`karin_studio/tools/`）

| 脚本 | 作用 |
|---|---|
| `build_projects.py [--ids id1,id2]` | 从 `Karin_studio.blend`（karin，含旧控制绑定）或运行时 GLB（其余 4 个）构建项目：角色卡→参数、自动服装克隆与固定点、次级骨骼、生成 Run、保存 .blend 并导出单 clip GLB。日志 `_build_projects.log` / `_build_projects_report.json`。 |
| `verify_projects.py` | 打开 5 个项目检查清单/参数/`Run` fcurve/帧范围/闭环/服装对象/隐藏状态，以及材质 Base Color/Alpha 贴图连线与错误自发光已清除（`VERIFY_PROJECTS OK`）。 |
| `test_studio_shell.py` | 纯 Python 自检：角色卡无数字、参数文件有效、动作采样与调参收敛（`STUDIO_SHELL_OK`）。 |
| `test_cloth_run_blender.py` | 验证已安装插件注册、项目打开、NeDO 短帧求解与多服装配置（`CLOTH_RUN_OK`）。 |
| `test_multi_cloth_blender.py` | 遍历 5 个项目的全部 12 件服装做短帧 NeDO 冒烟，校验固定点目标存在、固定点数、碰撞体（`MULTI_CLOTH_OK`）。 |
| `test_ui_ops_blender.py` | 端到端调用面板操作符：读取→动作调参（手动 1 轮）→生成→布料调参（手动 1 轮）→导出 GLB 校验只含 Run（`UI_OPS_OK`）。 |
| `test_fresh_env_blender.py` | 把 azuki/karin 工程整个复制到临时目录（模拟全新环境）打开，校验清单无绝对路径、卡/参数/纹理在副本内、图片 packed 且为相对路径，并用已装插件重新生成 Run、导出到副本自己的 `export/`（`FRESH_ENV_OK`）。 |

安装/更新插件：源码在 `karin_studio/addons/karin_anim_assistant/`；本机 Blender 5.3 的已安装目录为 `%APPDATA%\Blender Foundation\Blender\5.3\scripts\addons\karin_anim_assistant`，覆盖其中的 `.py` 与 `adapters/*.py` 后重启 Blender。旧版已备份到 `karin_studio/addons_backup/karin_anim_assistant_0.1.8/`。

## 已知限制

- 角色卡是纯文字，初始数值由关键词规则推断；对未预置的角色/定位会回落到通用默认值，之后需要通过“动作调参/穿模调参”迭代。
- NeDO 求解依赖本机已安装的 `nedo_sim`（`bl_ext.user_default.nedo_sim`）；布料调参以短帧范围验证通过，整段服装全部重算耗时较长。
- 模型没有可用的面部表情 morph（packs_batch 的静态网格无 blendshape；运行库 GLB 中可见的脸部形态键在构建的项目里不存在），因此“脸模运动”目前没有实际形态键驱动；需要带 morph 的源模型时再接入。
- 旧版 v0.1.8 的 Karin 专用面板与测试（`test_studio.py` 等）保留作历史参考，已被本版项目化流程取代。
