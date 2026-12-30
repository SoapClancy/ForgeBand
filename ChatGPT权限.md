# 让 ChatGPT 写得进 ForgeBand

这份是给人看的，要你自己动手。它在放宽 ChatGPT 的权限，所以别让 AI 替你改。

## 什么时候需要

ChatGPT 加入团队时说「没有写权限」「数据库只读」，就是它：ChatGPT 的沙盒默认只让聊天写自己所在的文件夹。

- 代码在这台电脑上的项目：把聊天开在那个项目的文件夹里就行，不用看下面。
- 代码在 SSH 服务器上的项目：团队的记录在 ForgeBand 这个文件夹里。要么把聊天直接开在这里，要么照下面设一次，以后开在哪里都行。

Claude 不用设。

## 怎么设

1. 打开 `~/.codex/config.toml`。在访达里按 ⌘+Shift+G，粘贴 `~/.codex` 就到了。先复制一份备用。

2. 在文件**最上面**，第一个 `[...]` 之前，加一行：

   ```toml
   default_permissions = "forge"
   ```

3. 在文件**最后**加上这几行，路径换成你电脑上 ForgeBand 的完整路径：

   ```toml
   [permissions.forge]
   extends = ":workspace"

   [permissions.forge.workspace_roots]
   "/Users/你的用户名/Development/ForgeBand" = true
   ```

   不知道完整路径，就在终端里进到这个文件夹，运行 `pwd`。

4. 看看文件里有没有这些旧写法，有就先去掉，两套不能一起用：`sandbox_mode = …`，以及 `[sandbox_workspace_write]` 和它下面的几行。原来就有 `default_permissions` 的，不要写两行，改原来那行。

5. 退出 ChatGPT 再打开。在聊天的权限那里选「自定义」，再把加入团队的话贴一次。

## 设完以后

- 用这个权限的聊天，除了自己的文件夹，还能写 ForgeBand 这个文件夹，包括工具本身和里面各个服务器项目的团队记录。别的文件夹照旧写不了。
- 这只管写文件，不管联网。ChatGPT 用 `ssh` 连服务器时，可能还会弹窗问你。
- 不想要了：删掉第 2、3 步加的几行，再重开 ChatGPT。

## 还是不行

- ChatGPT 打不开，或说配置有错：多半是第 2 步那行写到了某个 `[...]` 下面，或新旧两套都在。换回备用的那份，重来一次。
- 还说写不进去：看聊天的权限是不是「自定义」，路径有没有写错。
- 公司管着的电脑，管理员可能不让改权限。那就把聊天直接开在 ForgeBand 文件夹里。

这个功能官方还在测试，写法可能会变，以官方说明为准：[权限](https://developers.openai.com/codex/permissions)、[配置](https://developers.openai.com/codex/config-reference)（2026-12-30 查的）。
