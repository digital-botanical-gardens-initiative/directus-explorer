use anyhow::Context;
use diesel::{Connection, PgConnection};
use pg_diesel::{PgDieselDatabase, database::PgDieselDatabaseBuilder};
use sqlippy::prelude::*;
use serde_json::json;

fn main() -> anyhow::Result<()> {
    let mut connection = PgConnection::establish(&std::env::var("DATABASE_URL")?).context("opening audit database")?;
    let database = PgDieselDatabase::try_from(PgDieselDatabaseBuilder::default().connection(&mut connection).catalog("audit").schema("directus_app")).context("loading application catalog")?;
    let mut constrainer = DefaultConstrainer::<PgDieselDatabase>::default();
    let selection = std::env::args().skip(1).collect::<Vec<_>>();
    for rule in constrainer.rules() {
        if rule.kind() == RuleKind::Function || (!selection.is_empty() && !selection.iter().any(|name| name == rule.metadata().name)) {
            constrainer.set_rule_level(rule.metadata().name, Level::Allow);
        }
    }
    eprintln!("Catalog loaded");
    let _ = constrainer.visit_schema(&database, &mut |diagnostic| {
        let result = match diagnostic {
            Error::Violation(finding) => json!({"rule": finding.rule().name, "group": finding.rule().group.to_string(), "level": finding.level().to_string(), "object": finding.object(), "message": finding.message(), "resolution": finding.resolution()}),
            other => json!({"diagnostic": other.to_string()}),
        };
        println!("{result}");
        std::ops::ControlFlow::Continue(())
    });
    Ok(())
}
