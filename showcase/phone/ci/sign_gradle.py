"""Wires release signing into the generated Android project (Tauri's Android signing guide), reading
gen/android/keystore.properties that CI writes from the repo secrets. Idempotent; fails loudly if Tauri's template moved."""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'app' / 'build.gradle.kts'
s = p.read_text()
if 'signingConfigs.getByName("release")' in s:
    sys.exit(0)
if 'import java.io.FileInputStream' not in s:
    s = 'import java.io.FileInputStream\n' + s
if 'import java.util.Properties' not in s:
    s = 'import java.util.Properties\n' + s
block = '''    signingConfigs {
        create("release") {
            val keystorePropertiesFile = rootProject.file("keystore.properties")
            val keystoreProperties = Properties()
            if (keystorePropertiesFile.exists()) {
                keystoreProperties.load(FileInputStream(keystorePropertiesFile))
            }
            keyAlias = keystoreProperties["keyAlias"] as String
            keyPassword = keystoreProperties["password"] as String
            storeFile = file(keystoreProperties["storeFile"] as String)
            storePassword = keystoreProperties["password"] as String
        }
    }
    buildTypes {'''
if s.count('    buildTypes {') != 1 or s.count('getByName("release") {') != 1:
    sys.exit('build.gradle.kts: the anchors moved, update ci/sign_gradle.py')
s = s.replace('    buildTypes {', block, 1)
s = s.replace('getByName("release") {', 'getByName("release") {\n            signingConfig = signingConfigs.getByName("release")', 1)
p.write_text(s)
print('release signing wired')
