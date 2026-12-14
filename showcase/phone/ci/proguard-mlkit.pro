# Release builds shrink the app with R8, which removed ML Kit's barcode registrar (its constructor is only reached by
# reflection). ML Kit then never starts and the camera scan crashes the app. The emulator check saw it at startup:
#   ComponentDiscovery: NoSuchMethodException: com.google.mlkit.vision.barcode.internal.BarcodeRegistrar.<init> []
# Debug builds don't shrink, so they never showed it. Appended to the app's proguard-rules.pro by CI.
-keep class com.google.mlkit.** { *; }
-keep class com.google.android.gms.internal.mlkit_vision_barcode.** { *; }
-keep class com.google.android.gms.internal.mlkit_vision_common.** { *; }
-keep class * implements com.google.firebase.components.ComponentRegistrar { <init>(); }
-dontwarn com.google.mlkit.**
