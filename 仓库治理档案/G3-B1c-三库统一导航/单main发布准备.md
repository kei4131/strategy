# 单 main 发布准备

三个仓库最终各保留一个 main。新任务从获批的正式主线创建临时分支，经审查、验收、用户批准、正式归并和必要保全后及时清理。历史以原 SHA、必要标签和固定入口可达性保全。

- strategy 候选继承当前 main。review 候选继承现 main、G3-A 和 G3-B1a；G1 与 W-D-PRE-01 的独有历史在删除旧分支前需要固定锚点，已有退役标签继续保留。
- money 候选从 D2-R1 完整交付派生，和旧 main 分叉。先由管理员建立并回读获批的旧版历史标签。G3-B3 维护窗口使用 GitHub 支持的重命名流程临时让出旧 main，再将获批候选命名为 main，核默认项、规则集、保护、分支引用及恢复入口。出现失败时保留两套历史并按获批流程反向恢复名称。
- 正式切换前复查三库 refs、独有提交、发布、PR、外部链接、权限及 Windows 上未提交与未推送的材料。旧分支仅在正式主线和历史保全验收后逐批删除。逐分支的私有 SHA 及保全明细由受控工程交付提供。

[GitHub 支持的重命名流程](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-branches-in-your-repository/changing-the-default-branch) · [本机整体验收合同](G3-B2本机整体验收合同.md)
