mod engine;

use engine::{Engine, Request};
use serde_json::Value;
use tauri::State;

#[tauri::command]
async fn workspace_request(state: State<'_, Engine>, request: Request) -> Result<Value, String> {
    let engine = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || engine.run(request))
        .await
        .map_err(|_| "StyleForge worker stopped unexpectedly".to_owned())?
}

fn main() {
    tauri::Builder::default()
        .manage(Engine::default())
        .invoke_handler(tauri::generate_handler![workspace_request])
        .run(tauri::generate_context!())
        .expect("failed to start StyleForge");
}
