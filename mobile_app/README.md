# 拾见移动端

安卓应用使用 Capacitor 打包 `../mobile_web`。安装和连接方式见 [拾见使用说明](../MOBILE_APP.md)。

重新打包需要 JDK 21、Android SDK 35 和 Node.js。从本目录执行以下命令。

```powershell
npm ci
npx cap sync android
cd android
.\gradlew.bat assembleDebug
```

构建产物位于 `android/app/build/outputs/apk/debug/app-debug.apk`。
