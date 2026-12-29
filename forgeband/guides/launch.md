# 上架
把一个 app 交到别人手里之前，哪些事要用户定，哪些事容易漏。进商店，或者把 Mac 版直接给人下载，都用这一份。下面的数字、期限是 2026-12-29 从官网抄的，用之前打开链接再看一遍。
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
## 容易漏的
1. 同一件事常写在好几处：说明、商店文案、隐私政策、下载页、app 里。定了一件，就把几处都查一遍，对不上的一起改。
2. 上传前看一眼现在要求的 Xcode 和 SDK，还有快到期的新规定。 https://developer.apple.com/news/upcoming-requirements/
3. 自己发的 Mac 版，要在一台没装过开发工具的 Mac 上，从真的下载页下载、打开一次。没有这样的机器，就告诉用户没测。
4. 名字改了，网址、备案、图标、截图、权限说明里的旧名字都要找一遍。
