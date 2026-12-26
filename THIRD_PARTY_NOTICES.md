# 第三方资源声明 · Third-party notices

[MIT](LICENSE) 适用于拾知原创部分。以下资源和依赖保留各自的授权及归属。Third-party works remain subject to their own licenses.

## 图标与界面 · Icons and interface

- Phosphor Icons, Copyright (c) 2020 Phosphor Icons, MIT. The desktop imports `@phosphor-icons/react`. The [home icon sprite](backend/static/home/icons.svg) includes the license, also available in [phosphor-license.txt](frontend/public/phosphor-license.txt).
- 页面引用系统字体和本机字体回退栈，不分发字体文件。文档截图来自本项目的虚构演示，品牌标记与封面来自项目内的矢量资源。No font files, third-party application icons, private screenshots or recordings are bundled.
- [方法卡](backend/app/resources/methods.json)保留 OpenAI、GOV.UK Service Manual、Atlassian Team Playbook 和 Product Talk 的参考标题与网址。外部文章、网站和商标归相应权利人。References do not imply endorsement or grant rights to the linked works.
- [试读书架](backend/workspace_trial/reading_shelf.json)列出公开技术文章、论文与产品方法的标题、参考链接和项目编写的导读。原作和商标归相应权利人。The reading list links to published sources and includes original reading notes. Linked works retain their own rights.
- 可选的本机图片文字识别通过[源文件](backend/app/tools/figure_text.m)调用 macOS 的 Foundation、ImageIO 和 Vision。系统框架及识别模型由操作系统提供，不随源码分发。The optional OCR helper uses system frameworks supplied by macOS.

## 软件依赖 · Dependencies

依赖按锁文件下载，仓库不分发安装后的包、第三方运行时或编译产物。安装及再分发时请查看具体版本的许可文件。The source archive contains dependency metadata. Check upstream license files before redistributing installed dependencies or a compiled application.

| 范围 | 依赖示例与适用许可 | 清单 |
| --- | --- | --- |
| Python | FastAPI, SQLAlchemy, Alembic, Pydantic, python-docx (MIT), Uvicorn, HTTPX, pypdf (BSD), cryptography (Apache-2.0 or BSD-3-Clause), Playwright (Apache-2.0) | [pyproject.toml](backend/pyproject.toml) · [uv.lock](backend/uv.lock) |
| Web | Next.js, React, Vite, Vitest, Zod, Tailwind CSS (MIT), TypeScript (Apache-2.0), caniuse-lite (CC-BY-4.0), platform-specific sharp/libvips packages (including Apache-2.0 and LGPL-3.0-or-later) | [package.json](frontend/package.json) · [package-lock.json](frontend/package-lock.json) |

外部客户端、模型和服务不随本项目分发，使用时遵循各自条款。External clients, models and services are separate products.

## 开发工具包 · Toolkit

项目开发使用了 Idea to Launch Kit。此仓库独立运行，无需该工具包。下列声明保留工具包原有归属。The following notice preserves the upstream toolkit attribution.

MIT License

Copyright (c) 2025 hubooooooo

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
