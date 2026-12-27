//! Puts the icons, the version and the manifest into the program.

fn main() {
    println!("cargo:rerun-if-changed=icons");
    println!("cargo:rerun-if-changed=../packaging/icon.ico");
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }
    let mut resource = winresource::WindowsResource::new();
    resource
        .set_icon_with_id("../packaging/icon.ico", "1")
        .set_icon_with_id("icons/recording.ico", "2")
        .set("FileDescription", "SpeechPad")
        .set("ProductName", "SpeechPad")
        .set_manifest(include_str!("app.manifest"));
    resource.compile().expect("the resources of the program");
}
