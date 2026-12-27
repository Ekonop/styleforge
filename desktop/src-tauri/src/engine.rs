use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{
    io::Write,
    process::{Command, Stdio},
    sync::{Arc, Mutex},
};

const BOOTSTRAP: &str = r#"
import sys, types
sources = {
    'core': sys.argv[1], 'gates': sys.argv[2], 'scan': sys.argv[3], 'desktop': sys.argv[4]
}
sys.argv[1:] = []
package = types.ModuleType('styleforge')
package.__path__ = []
sys.modules['styleforge'] = package
for name, source in sources.items():
    qualified = f'styleforge.{name}'
    module = types.ModuleType(qualified)
    module.__package__ = 'styleforge'
    sys.modules[qualified] = module
    exec(compile(source, qualified, 'exec'), module.__dict__)
sys.modules['styleforge.desktop'].main()
"#;

#[derive(Deserialize, Serialize)]
#[serde(tag = "action", rename_all = "snake_case", deny_unknown_fields)]
pub enum Request {
    Workspace {},
    Preview {
        profile: String,
        harnesses: Vec<String>,
        #[serde(default)]
        select: bool,
    },
    Apply {
        profile: String,
        harnesses: Vec<String>,
        token: String,
        #[serde(default)]
        select: bool,
    },
    Check {
        path: String,
        staged: bool,
        status: bool,
    },
    Scan {
        harnesses: Vec<String>,
        project: Option<String>,
    },
    SaveProfile {
        profile: Value,
    },
}

#[derive(Clone, Default)]
pub struct Engine(Arc<Mutex<()>>);

#[derive(Deserialize)]
#[serde(untagged)]
enum Response {
    Data { data: Value },
    Error { error: String },
}

impl Engine {
    pub fn run(&self, request: Request) -> Result<Value, String> {
        let _guard = self.0.lock().map_err(|_| "StyleForge worker lock failed")?;
        let input = serde_json::to_vec(&request).map_err(|_| "Invalid StyleForge request")?;
        let mut child = Command::new("python3")
            .args([
                "-I",
                "-B",
                "-c",
                BOOTSTRAP,
                include_str!("../../../styleforge/core.py"),
                include_str!("../../../styleforge/gates.py"),
                include_str!("../../../styleforge/scan.py"),
                include_str!("../../../styleforge/desktop.py"),
            ])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|error| format!("Could not start Python 3: {error}"))?;
        let write_result = child.stdin.take().unwrap().write_all(&input);
        let output = child
            .wait_with_output()
            .map_err(|error| error.to_string())?;
        write_result.map_err(|error| error.to_string())?;
        if !output.status.success() {
            return Err(format!("StyleForge engine exited with {}", output.status));
        }
        match serde_json::from_slice(&output.stdout)
            .map_err(|_| "Invalid StyleForge engine response")?
        {
            Response::Data { data } => Ok(data),
            Response::Error { error } => Err(error),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_unknown_commands_and_fields() {
        for request in [
            r#"{"action":"shell"}"#,
            r#"{"action":"workspace","shell":"git"}"#,
        ] {
            assert!(serde_json::from_str::<Request>(request).is_err());
        }
    }

    #[test]
    fn embedded_engine_surfaces_real_git_errors() {
        let result = Engine::default().run(Request::Check {
            path: "/styleforge-nonexistent-workspace".into(),
            staged: false,
            status: false,
        });
        assert!(result.unwrap_err().contains("an existing directory"));
    }
}
