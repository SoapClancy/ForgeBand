# 手机和手表模拟器连不上

什么样子：`WCSession` 不激活，或激活了但 `isReachable` 是否、消息和状态到不了对方，报 7006 或 4099。先别改应用的代码。

为什么：Xcode 27.3 的模拟器里，系统服务 `com.apple.appconduitd` 自己起不来。装了应用、配了对也没用。

怎么办（只对自己领到的那一对，写明编号）：
1. 先开手机，再开手表，各自等开机完成：`xcrun simctl boot 编号 && xcrun simctl bootstatus 编号`。
2. 跑 `sim-watch-link.sh 手机编号 手表编号`。它只在这两台里启动那个服务，原来就在跑的不碰，中途失败会自己撤回。
3. 两边的应用都退出，再重新打开。

- 每次开机都要重跑，关机就没了。重复跑没有坏处。
- 只看状态加 `--status`，撤销加 `--undo`。
- 跑完能用：激活、`isReachable`、`sendMessage` 和回复、`updateApplicationContext`，两个方向都行。
- `transferFile`、`transferUserInfo` 跑完也不行：苹果写明模拟器不支持。发送方会说成功，对方收不到。用真机测。
- 跑完以后手表应用会跟着手机应用走，和真机一样：先装手机的，再装手表的。刚卸载过手机应用就装手表应用，可能报 `IXErrorDomain 24`，等几秒再装。
- 只在 Xcode 27.3、iOS 27.3、watchOS 27.3 上实测过。应用在后台时能不能收到没测过，真机没测过。报告里写明是在模拟器上测的。
