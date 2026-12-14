//! JARVIS in the background on Android: the Kotlin side (android/) is a foreground service; the page drives it with
//! `plugin:jarvis-bg|start|stop|status|refresh` and the usual permission commands. Elsewhere it does nothing.
use tauri::{plugin::{Builder, TauriPlugin}, Runtime};

pub fn init<R: Runtime>() -> TauriPlugin<R> {
    Builder::new("jarvis-bg")
        .setup(|_app, _api| {
            #[cfg(target_os = "android")]
            { let _ = _api.register_android_plugin("com.bensalma4.jarvis.bg", "BackgroundPlugin")?; }
            Ok(())
        })
        .build()
}
