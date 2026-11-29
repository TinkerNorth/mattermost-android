# Add project specific ProGuard rules here.
# By default, the flags in this file are appended to flags specified
# in /usr/local/Cellar/android-sdk/24.3.3/tools/proguard/proguard-android.txt
# You can edit the include path and order by changing the proguardFiles
# directive in build.gradle.
#
# For more details, see
#   http://developer.android.com/guide/developing/tools/proguard.html

# Add any project specific keep options here:
-keepattributes InnerClasses

-keep class io.jsonwebtoken.** { *; }
-keepnames class io.jsonwebtoken.* { *; }
-keepnames interface io.jsonwebtoken.* { *; }

# WatermelonDB looks up this method by its literal class and method name in JNI.
-keep,allowoptimization class com.nozbe.watermelondb.jsi.JSIInstaller {
    static java.lang.String _resolveDatabasePath(java.lang.String);
}

# TurboLog's Logback patterns instantiate token converters through public constructors.
-keep,allowoptimization class ch.qos.logback.** extends ch.qos.logback.core.pattern.Converter {
    public <init>();
}

# Expo reads Kotlin record annotations through reflection to decode JavaScript options.
-keep @interface expo.modules.kotlin.records.Field { *; }
-keep @interface expo.modules.kotlin.records.Required { *; }
