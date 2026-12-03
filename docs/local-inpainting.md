# 立绘母版、细化与差分

在默认视觉小说模板中先通过「角色概览」。选择在线或本地立绘 Group 的候选，也可在「CharaDesign 母版」导入已经确认的 PNG。透明立绘建议使用 RGBA PNG。母版保存角色设计的审核版本、画布和底部居中锚点。

| 工作台 | 选用与验收 |
| --- | --- |
| 高分辨率细化 | 选中已通过的母版。ComfyUI 默认按 2× 放大并细化，也可导入同宽高比的放大图。 |
| 局部修脸 | 输入可选已通过的细化版或母版。导入一张同尺寸黑白 PNG 遮罩后生成，或登记在外部完成的修脸图。 |
| 立绘差分 | 选已通过的修脸、细化或母版，填写实际表情名，例如「睁眼惊讶」。用同尺寸遮罩生成，或导入外部制作的差分。 |

白色遮罩区域重绘，黑色区域保留，灰色边缘用于过渡。生成时输入要改动的特征。ComfyUI 输入宽高须为 8 的倍数，输出单边最多 3072 像素、总面积最多 4,194,304 像素。候选和已通过母版可调透明度叠图，比较五官、轮廓与贴片边缘。在表情差分节点每次选择同一已通过基底，避免连续改写造成偏移。

插件管理中启用 ComfyUI 连接器，配置服务地址与 checkpoint，可选 LoRA。外部图像编辑只需导入候选，无需配置连接器。登记候选后点「通过」，演出绑定可从相应的已通过节点使用它。[连接器配置](comfyui-local-image.md)

## MCP

- 用 `production_media_options` 读取节点已通过的基底、项目素材及候选任务。
- 用 `pipeline_run` 指定节点实例和 `production_portrait_submit`。参数包括 `base_asset_id`、`prompt`，局部修脸和差分还要提供 `mask_asset_id`，差分要提供 `variant`。可选 `seed`、`steps`、`cfg`、`weight`、`denoise` 和 `negative`。用 `image_job` 查看候选，用 `image_replay` 基于相同输入复跑。
- 用 `production_portrait_review` 登记 `job_id` 或 `asset_id`。有多张候选时指定 `filename`。对导入图可用 `production_portrait_compare` 读取两张图的画布。
- 用主方法返回的 `workflow_run_id` 提交给 `pipeline_action` 的 `run_id` 审核通过。保留原母版、遮罩哈希、角色、审核版本、图和有效生成参数，供复查和复跑。
