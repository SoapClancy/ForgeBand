# 上架
把一个 app 交到别人手里之前，哪些事要用户定，哪些事容易漏。进商店，或者把 Mac 版直接给人下载，都用这一份。下面的数字、期限是 2026-12-29 从官网抄的（内购、邀请码、TestFlight、核对版本这几段是 2026-12-30），用之前打开链接再看一遍。
## 怎么问用户
1. 先自己查：代码、`launch/`、`band item list 决定`。定过的不再问；查得到的写上「查到的」，不拿来问。用不上的删掉，不照抄这份清单。
2. 剩下的一次给全，按急的排：先是会挡住别的事的，再是要等很久的，再是要用户本人办的，最后是随时能定的。
3. 每件写四样：要定什么、有哪几种选法、你建议哪种和为什么、不定会挡住什么。查过但没有答案的，直接说没有。
4. 用户定了就记：`band item add 决定 "…" --user`。没定的写在 `launch/log.md` 最上面，下次接着问，已经问过的不催。
5. 一件没定，只停它挡住的那几步，别的照做。
## 要用户定的
1. **开发者账号**：哪天到期，谁去续。过期了，商店里的 app 全部下架，也不能公证、上传、管证书；已经装好的还能用。到期前 30 天就能续。看到「已过期」要请用户亲自登录确认，不靠旧截图。 https://developer.apple.com/help/account/membership/renewal/
2. **用个人还是公司**：个人账号在商店里显示的就是真实姓名，不能换成别的名字；公司名第一次建 app 时填，以后改不了。备案用谁的名义，要一起想。 https://developer.apple.com/help/app-store-connect/create-an-app-record/set-your-developer-name/
3. **上哪些国家和地区**：
   - 中国大陆：先查这个 app 要不要备案。要的话，得选好名义和云服务商，本人办；各省审核一般 1 到 20 个工作日，前面还有初审和短信核验。商店里的简体中文资料要和备案的对得上。游戏、书刊、新闻、宗教、AI 生成内容另有要求；老 app 也有补声明的期限（2027-01-31）。没办好只影响大陆，别的地区可以先上。 https://help.aliyun.com/zh/icp-filing/basic-icp-service/user-guide/icp-filing-application-overview https://developer.apple.com/help/app-store-connect/manage-compliance-information/view-china-mainland-compliance-information/
   - 欧盟：要声明算不算「经营者」。算的话，地址、电话、邮箱会公开在商店页上；个人可以用邮政信箱。只列事实，由用户自己定。 https://developer.apple.com/help/app-store-connect/manage-compliance-information/manage-european-union-digital-services-act-trader-requirements/
4. **怎么给别人用**：手机版先 TestFlight 还是直接上架；Mac 版进商店，还是公证后自己放下载。没给外人用过的，建议先 TestFlight：一个版本能测 90 天，给外面的人测，第一个版本也要审。 https://developer.apple.com/help/app-store-connect/test-a-beta-version/testflight-overview/
5. **最低支持哪个系统**：写的最低版本，有没有真的跑过？没有就两条路：下载旧系统的模拟器试一遍（几 GB，先问），或者把最低要求提到试过的版本。不能只凭编译通过就写支持。
6. **网址放哪**：隐私政策网址是必填的，app 里面也要能点到；还要支持页，自己发的 Mac 版要有下载页。选一个能长期用的地址，内容照代码里真的收集了什么写。 https://developer.apple.com/app-store/review/guidelines/
7. **代码要不要公开**：先看历史记录里有没有密钥、提交邮箱、本机路径、别的项目的名字。删掉文件，旧记录里还在。没理由公开就建议保持私有。
8. **自己发的 Mac 版，怎么知道有新版**：商店会自动更新，自己发的不会。建议加提示，并且能关掉。加了就会联网，「不需要互联网」这类话、隐私政策要一起改。
9. **会动到用户电脑或花钱的测试**：让电脑睡眠、重启、改系统设置、真付款，都要先问，说清会发生什么、多久、怎么恢复。没同意就写「没测」。
10. **收不收费，怎么收**：免费、买断、内购还是订阅。在商店版里解锁数字功能，要走内购；买断过的和订阅，要有「恢复购买」。每种内购的第一个，要和新的 app 版本一起送审。 https://developer.apple.com/app-store/review/guidelines/ https://developer.apple.com/help/app-store-connect/manage-submissions-to-app-review/submit-an-in-app-purchase/
11. **要不要邀请码**：先问清这个码换来什么。
   - 换来付费功能（输入就激活）：商店版不能用自己做的激活码、许可证、二维码，会被拒。改用苹果的「优惠代码」：可以全免，能在 app 里输入（iOS 16.3、macOS 15 起），码最长半年有效；要 app 已经上架、那个内购已经过审，才能发正式的码。所以首次上架前发不了，测试用沙盒码。 https://developer.apple.com/help/app-store-connect/manage-in-app-purchases/create-offer-codes-for-in-app-purchases/
   - 只决定谁能注册、不换来付费内容：规则没有点名，算有风险，别说一定能过。送审时给审核一个能用的码或演示账号，备注里写清楚。 https://developer.apple.com/app-store/review/guidelines/
   - 自己发的 Mac 版：不归商店管，可以用自己的激活码。要定：谁发码、一个码能用几台、换电脑怎么办、断网能不能用、怎么作废、退款怎么办。
   - 两种版本都有的：在自己网站买的，商店版登录后可以用，但 app 里也要能用内购买到同样的东西。
## TestFlight
1. 先定给谁测：自己团队里的（最多 100 人），还是外面的人（最多 1 万人，第一个版本要审）。测试版也要守审核规则，上面说的激活码一样不行。 https://developer.apple.com/help/app-store-connect/test-a-beta-version/testflight-overview/
2. 测试里买内购不会真扣钱。买、取消、恢复购买、过期、用码，都要试；没试的写「没测」。
3. 每个构建最多测 90 天，写下哪天到期；到期前要换新的。
4. 正式送审就选测过的那个构建。重新打了包，就算新的，要重测、重新核对。
## 放行前核对版本
版本号给人看，构建号分清是第几个包，提交号说明是哪份代码。三样缺一样，都说不清商店里的是不是审过的那一份。 https://developer.apple.com/help/app-store-connect/manage-builds/upload-builds/
1. 请开发在打包时把完整提交号写进 app（例如 Info.plist 里加一项），代码有没提交的改动就不许打正式包。以前的包没有这一项，就重新打，不靠回忆补。
2. 三处各读一遍（前两处在上传前，第三处在开测、提交前），抄进 `launch/log.md`：审过的提交；安装包里读出来的（`plutil -p` 看 Info.plist）；商店后台选中的构建。后台看不到提交号，就用版本号和构建号对到那个包。
3. 主 app 和里面的小组件、手表 app，版本号和构建号也要一致。
4. 核对完又改了代码、换了包、换了构建，就从头再核对一次。
5. 「发布」和「上架」各做一遍，各写各的结果。只有一个聊天时，在打包后、提交前各查一次。
## 容易漏的
1. 同一件事常写在好几处：说明、商店文案、隐私政策、下载页、app 里。定了一件，就把几处都查一遍，对不上的一起改。
2. 上传前看一眼现在要求的 Xcode 和 SDK，还有快到期的新规定。 https://developer.apple.com/news/upcoming-requirements/
3. 自己发的 Mac 版，要在一台没装过开发工具的 Mac 上，从真的下载页下载、打开一次。没有这样的机器，就告诉用户没测。
4. 名字改了，网址、备案、图标、截图、权限说明里的旧名字都要找一遍。
