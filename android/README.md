# Copilot Monitor Android

Android 8.0 及以上可安装。首次启动确认项目示例地址，或填入你自己的 HTTPS Streamlit 部署。请在信任服务端后再输入 GitHub Token。

APK 使用现有 Python 后端与 Streamlit 面板。手机需要能访问部署地址，数据库迁移仍由服务端执行。站点按钮用于切换地址。外部 HTTPS 链接在浏览器中打开。

## 保持登录

打开应用后，先确认并连接可信的 HTTPS 面板。点顶部的「保持登录」，输入 GitHub 用户名和 Token，点「保存并登录」。应用用 Android Keystore 的密钥加密凭据，面板接下来收到一次正常登录请求。下次启动会在同一站点自动提交。Token 失效时在这里更新。

点面板的「退出登录」会阻止后续自动登录。点「保持登录 → 退出并忘记」会立即删除本机的加密凭据并退出。切换面板地址也会清除旧凭据。

## 图表加载

客户端按服务器的 HTTP 缓存规则加载静态文件。图表资源加载失败时，已开启保持登录的应用会自动重载一次。其他情况可点「重新加载」。Streamlit Cloud 的保持登录支持同源嵌入的面板。

## 构建

需要在 Windows 上使用 PowerShell 7.4+、JDK 17、Android SDK Platform 35 和 Build Tools 35.0.0。运行 `build.ps1`，传入 `-Jdk`、`-AndroidJar`、`-BuildTools`、`-WorkDirectory` 和 `-OutputApk`。选择一个不存在的临时构建目录。输出是签名后的 APK。

首次构建会生成 `.signing/release.p12` 和 Windows 用户加密的密码文件。后续更新应保留原签名和应用 ID，并提高版本号。保密保存签名材料；密码文件需用生成它的 Windows 用户解密。
