# Android 构建

[项目首页](../README.md) · [移动端连接](../MOBILE_APP.md)

应用使用 Capacitor 7 打包 [mobile_web](../mobile_web/) 中的静态页面，包名为 `cn.shijian.campuslostfound`。匹配和复核由电脑端提供。

在 Windows 上安装 Node.js 20 或更高版本、JDK 21 和 Android SDK 35。设置 `JAVA_HOME` 和 `ANDROID_HOME`，在仓库根目录打开 PowerShell。

```powershell
Set-Location mobile_app
npm ci
npx cap sync android
Set-Location android
.\gradlew.bat :app:assembleDebug
```

产物位于 `mobile_app/android/app/build/outputs/apk/debug/app-debug.apk`。首次构建需要网络下载 npm 和 Gradle 依赖。前端修改后，重新同步资源并打包。不要提交本机 SDK 路径、签名密钥和构建目录。
