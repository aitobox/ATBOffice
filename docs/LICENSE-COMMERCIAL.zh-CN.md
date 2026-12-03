# ATBOffice 商业授权说明 (Commercial License)

[English](LICENSE-COMMERCIAL.md) | **简体中文**

**ATBOffice** 采用**双协议（Dual-License）**模式发布：同时提供 **GNU Affero General Public License v3.0 (AGPLv3)** 开源协议（见根目录 [LICENSE](../LICENSE)）以及 **ATBOffice 商业授权（`LicenseRef-ATBOffice-Commercial`）**。

---

## 1. 双协议总览 (Dual-Licensing Overview)

| 授权方式 | 适用对象与场景 | 核心义务与权利 |
|---|---|---|
| **开源版（GNU AGPLv3）** | 个人学习研究、内部非分发/非对外服务使用、遵循 AGPLv3 的开源项目 | 免费使用与修改；一旦分发（含二进制）或**通过网络向用户提供交互服务（AGPLv3 第 13 条）**，必须以 AGPLv3 协议向所有接收方/网络用户公开完整对应源代码。 |
| **商业版（Commercial License）** | 闭源商业集成、应用商店分发、商业 SaaS / 在线办公、企业定制与 SLA 支持 | 由版权方 **AiToBox** 单独签署书面商业授权协议，免除 AGPLv3 的传染性开源义务及第 13 条网络交互源码公开义务（仅限 ATBOffice 本体代码，第三方依赖详见第 3 节）。 |

---

## 2. 需要商业授权的典型场景 (When You Need a Commercial License)

如果你或你的组织存在以下任一需求，必须向 **AiToBox** 购买商业授权：

1. **闭源集成与 OEM 嵌入**：将 ATBOffice 的源码、核心组件或编译产物集成到专有（闭源）桌面软件、企业套件或硬件/终端设备中，且不希望受 AGPLv3 开源义务约束。
2. **封闭应用商店分发**：将 ATBOffice 或基于其衍生的产品上架 **macOS App Store**、Microsoft Store 等在分发条款、DRM/沙盒签名或再分发机制上与 AGPLv3 存在冲突或限制的应用商店渠道。
3. **商业 SaaS / 云端在线办公服务与私有化商业交付**：使用 ATBOffice 代码向外部客户或公众提供在线文档/表格/演示文稿处理、云端协同编辑、API 渲染等网络服务，或面向客户进行闭源私有化部署，而不希望按照 AGPLv3 第 13 条公开服务端全部完整对应源代码。
4. **企业级支持与法律保障**：需要官方商业技术支持、SLA 响应、定制化功能开发、知识产权保证或正式的商业软件采购合同/发票。

---

## 3. 授权范围与第三方依赖边界 (Scope & Third-Party Dependency Boundaries)

> **重要声明**：**ATBOffice 商业授权仅覆盖由 AiToBox 编写并享有版权的 ATBOffice 本体代码**，不改变、不替代、也无权再许可任何第三方开源组件或外部资源的原有许可证。商业被许可方在分发或运营基于商业授权的衍生产品时，仍须独立遵守以下第三方依赖各自的开源或商业许可条款：

### 3.1 核心框架与规划引擎边界

- **PySide6 / Qt 6（`LGPLv3` / `Qt Commercial License`）**
  - ATBOffice 当前使用 PySide6（Qt for Python）构建跨平台原生桌面界面。
  - **边界说明**：ATBOffice 商业授权不包含 Qt 商业授权。若以闭源形式商业分发（包括上架 **macOS App Store** 或打包为独立二进制安装包），分发方必须自行履行 **LGPLv3** 的合规义务（如保持 Qt 动态链接库可被最终用户替换/重链接、提供相应声明与 LGPLv3 副本、并满足应用商店对 LGPLv3 合规的限制），或另行向 The Qt Company 购买 **Qt Commercial License**。
- **LibreOfficeKit（LOK，计划引入的底层核心引擎，`MPL-2.0`）**
  - ATBOffice 后续计划引入 **LibreOfficeKit (LOK)** 作为底层文档解析、排版与渲染核心引擎。LOK 基于 **Mozilla Public License 2.0 (MPL-2.0)** 许可发布。
  - **边界说明**：MPL-2.0 属于**文件级弱传染（file-level copyleft）**协议，允许在商业/闭源软件中组合与调用；但如果你对受 MPL-2.0 覆盖的源文件本身进行了修改，针对这些已修改的 MPL-2.0 文件仍须履行 MPL-2.0 规定的源码公开与版权声明义务。ATBOffice 的商业授权不对 LibreOfficeKit 进行再许可。

### 3.2 其他随附开源依赖与资源

ATBOffice 同时依赖或随附以下第三方库与资源（完整鸣谢亦可在应用内「关于 → 开源许可证与鸣谢」中查看）：

- **运行时与文件格式依赖**：`lxml`（BSD-3-Clause）、`msoffcrypto-tool`（MIT）、`packaging`（Apache-2.0 / BSD-2-Clause）、`xlrd`（BSD）；以及基于 Apache OpenOffice / VibeOffice（Apache-2.0）参考实现的布局与兼容模块。
- **构建与打包工具链**：Nuitka（Apache-2.0）等构建工具用于生成各平台发行包。
- **随附字体与拼写词典**：内置字体 `Carlito`、`Caladea`、`Tinos` 遵循 **SIL Open Font License 1.1 (OFL-1.1)**；英文拼写与同义词词典（SCOWL / WordNet 等）遵循各自的宽松开源许可证（见 `src/atboffice/resources/fonts/OFL.txt` 与 `src/atboffice/resources/dict/LICENSES.txt`）。

使用商业授权时，须按各组件原始协议要求保留相应的版权声明、许可文本与归属声明。

---

## 4. 商务联系与授权申请 (Contact for Commercial Licensing)

- **版权所有方（Copyright Holder）**：AiToBox
- **商务联系邮箱（Email）**：`aitobox@outlook.com`
- **项目仓库（Repository）**：<https://github.com/aitobox/ATBOffice>

发送商务咨询邮件时，建议一并提供以下信息以便快速评估报价与授权方案：

1. 公司 / 组织名称及主体信息；
2. 目标使用场景（桌面客户端商业分发 / macOS App Store 上架 / OEM 集成 / 商业 SaaS 在线服务 / 私有化部署）；
3. 预计覆盖的终端规模、并发服务节点或席位数量；
4. 是否需要定制开发或企业级技术支持（SLA）。

> **法律提示**：本文件用于说明 ATBOffice 的双协议授权政策与边界；具体的商业授权范围、费用、期限与双方权利义务，均以 **AiToBox** 与被许可方正式签署的书面《ATBOffice 商业授权协议》为准。
