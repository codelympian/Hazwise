"""Content pools for the SYNTHETIC dataset. Every site, person and event here is fictional.

Each incident "family" holds interchangeable sentence pools. The generator draws
from them with a fixed random seed, so the dataset is varied but reproducible.
"""

SITES_A = {
    "KBR": "Kestrel Bay Refinery (fictional)",
    "NGT": "Northmoor Gas Terminal (fictional)",
    "HCW": "Halden Chemical Works (fictional)",
}
# Inconsistent spellings for the "messy" reports. Ground truth always uses the canonical name.
SITE_VARIANTS = {
    "KBR": ["Kestrel Bay Ref. (fictional)", "KBR - Kestrel Bay (fictional)"],
    "NGT": ["Northmoor Terminal (fictional)", "NGT Northmoor (fictional)"],
    "HCW": ["Halden Chem Works (fictional)", "HCW Halden (fictional)"],
}
AREAS = {
    "KBR": [
        "Crude Unit 1",
        "Tank Farm B",
        "Hydrotreater HT-2",
        "Flare Header",
        "Jetty 3",
        "Sulphur Recovery Unit",
    ],
    "NGT": [
        "Compressor House",
        "Slug Catcher Area",
        "Metering Skid M-4",
        "Pig Receiver Bay",
        "Utilities Block",
    ],
    "HCW": [
        "Solvent Recovery Plant",
        "Reactor Hall R-2",
        "Drum Filling Shed",
        "Acid Storage Bund",
        "Effluent Treatment",
    ],
}
CREWS = [
    "a two-person maintenance crew",
    "a contractor team of four",
    "the day-shift operators",
    "a three-person mechanical team",
    "the night-shift technician",
]
OWNERS = [
    "Maintenance Superintendent",
    "Area Operations Lead",
    "HSE Advisor",
    "Mechanical Engineer",
    "Permit Coordinator",
    "Site Training Coordinator",
    "Electrical Supervisor",
]

FAMILIES = {
    "hot_work": {
        "activity": "Hot work (welding and grinding)",
        "hazard_category": "Fire and explosion",
        "departments": ["Maintenance", "Mechanical"],
        "types": ["near_miss", "fire", "property_damage", "injury"],
        "equipment": [
            "Product line 6-P-112",
            "Tank T-204 roof nozzle",
            "Pipe rack support PR-7",
            "Vessel V-310 manway",
        ],
        "events": [
            "During welding on {equipment} in {area}, {crew} observed smoke rising from a drain funnel about 6 metres away. The funnel had not been covered with a fire blanket. Grinding sparks had travelled further than expected and ignited oily residue in the drain.",
            "{crew} was grinding a bracket near {equipment} when the portable gas detector alarmed at 12% LEL. Work stopped and the area was evacuated. A leaking flange gasket upstream was releasing hydrocarbon vapour into the work area.",
            "A welding habitat had been set up at {equipment}. Partway through the job the habitat's positive-pressure fan tripped, and the habitat's gas detection was not interlocked to stop the welding. The welder continued for several minutes before noticing.",
            "Cutting work on {equipment} produced molten slag that fell through grating onto insulation below. The insulation smouldered and was extinguished by the fire watch. The lower level had not been inspected before work started.",
        ],
        "immediate": [
            "Combustible material within 11 metres of the hot work was not removed or covered.",
            "The gas test was valid at the start of the shift but was not repeated after a two-hour break.",
            "No continuous gas monitoring was in place at the point of work.",
            "The fire watch was also assisting with the job and was not watching continuously.",
        ],
        "root": [
            "The hot work permit checklist did not require inspection of levels below grated floors.",
            "Isolation of the adjacent hydrocarbon line was assumed rather than verified on the permit.",
            "Hot work permits were issued without a site visit by the area authority because of workload.",
        ],
        "factors": [
            "inadequate gas testing",
            "time pressure to restart the unit",
            "fire watch not dedicated",
            "permit issued without site visit",
            "poor housekeeping",
        ],
        "conditions": [
            "Uncovered drain within spark range",
            "Oily residue on grating",
            "Leaking flange upstream of work",
        ],
        "acts": [
            "Continued work after detector alarm",
            "Did not repeat gas test after break",
            "Fire watch left post",
        ],
        "actual": [
            "Minor smouldering of insulation, extinguished with a dry powder extinguisher.",
            "No injury. Work stopped and area evacuated.",
            "Scorch damage to cable tray insulation.",
        ],
        "potential": [
            "Flash fire with serious burns to the welding crew.",
            "Fire escalating to the pipe rack and loss of the unit.",
            "Explosion inside the vessel with multiple fatalities.",
        ],
        "actions": [
            "Add inspection of lower levels and drains to the hot work permit checklist",
            "Require continuous gas monitoring with a 10% LEL alarm for all hot work in process areas",
            "Provide a dedicated, trained fire watch for every hot work permit",
            "Brief all permit issuers on mandatory site visits before issue",
        ],
        "lessons": [
            "Sparks from grinding can travel more than 10 metres and fall through grating.",
            "A gas test is only valid for the conditions at the time it was taken.",
            "A fire watch who is also working is not a fire watch.",
        ],
    },
    "confined_space": {
        "activity": "Confined space entry",
        "hazard_category": "Hazardous atmosphere",
        "departments": ["Operations", "Inspection"],
        "types": ["near_miss", "injury", "gas_release"],
        "equipment": [
            "Storage tank T-101",
            "Separator vessel V-205",
            "Sewer manhole MH-12",
            "Column C-301 bottom section",
        ],
        "events": [
            "An inspector entered {equipment} in {area} to carry out a visual inspection. Within ten minutes the personal monitor alarmed for low oxygen at 18.9%. The entrant left the space unaided. Nitrogen used for purging had not been fully displaced by air.",
            "{crew} prepared {equipment} for entry. The pre-entry gas test showed H2S at 2 ppm, within limits. During sludge removal the H2S reading rose to 14 ppm as deposits were disturbed. The attendant called the entrants out and the space was ventilated.",
            "The standby attendant at {equipment} left the entry point to collect tools. While unattended, an entrant felt dizzy and sat down inside the space. A passing operator noticed and raised the alarm. The entrant recovered after being helped out.",
            "Entry into {equipment} began before the blind list had been fully signed off. A valve on the inlet line was later found passing, allowing product vapour into the space.",
        ],
        "immediate": [
            "Atmospheric testing was not continuous during the work.",
            "The standby attendant left the entry point.",
            "Positive isolation by blinding had not been completed before entry.",
            "Disturbing sludge released trapped H2S.",
        ],
        "root": [
            "The confined space procedure allowed periodic rather than continuous gas monitoring.",
            "Purging and ventilation requirements were not specified in the entry plan.",
            "The blind list verification step was not linked to the entry permit.",
        ],
        "factors": [
            "inadequate gas testing",
            "attendant not dedicated",
            "incomplete isolation",
            "inadequate ventilation",
            "rescue plan not rehearsed",
        ],
        "conditions": [
            "Oxygen-deficient atmosphere",
            "Passing inlet valve",
            "Sludge containing H2S",
        ],
        "acts": [
            "Attendant left post",
            "Entry before isolation sign-off",
            "Monitor not worn at breathing zone",
        ],
        "actual": [
            "Entrant experienced dizziness and recovered after first aid.",
            "No injury. Space evacuated and ventilated.",
            "Brief exposure to H2S above the short-term limit.",
        ],
        "potential": [
            "Asphyxiation of the entrant and would-be rescuers.",
            "Fatal H2S exposure.",
            "Multiple fatalities from an uncontrolled rescue attempt.",
        ],
        "actions": [
            "Make continuous four-gas monitoring mandatory for all confined space entries",
            "Link blind list sign-off to the entry permit so entry cannot be authorised before isolation",
            "Run quarterly confined space rescue drills",
            "Require a dedicated standby attendant who may not leave the entry point",
        ],
        "lessons": [
            "Purge gas must be fully displaced and verified before entry.",
            "Disturbing sludge can release toxic gas long after the initial test.",
            "The attendant's only job is to watch the entrants.",
        ],
    },
    "chemical_handling": {
        "activity": "Chemical handling",
        "hazard_category": "Chemical exposure",
        "departments": ["Operations", "Laboratory"],
        "types": ["injury", "near_miss", "environmental"],
        "equipment": [
            "Caustic dosing pump P-45",
            "Sulphuric acid IBC",
            "Solvent drum line",
            "Amine sample point SP-9",
        ],
        "events": [
            "An operator disconnected a hose at {equipment} in {area} without first confirming that the line had been depressurised. Residual caustic sprayed onto the operator's forearm. The safety shower was used immediately.",
            "While taking a sample at {equipment}, the sample valve stuck open. Hot amine splashed onto the technician's face shield and overalls. The technician was wearing the required face shield, which prevented eye injury.",
            "{crew} was transferring solvent from drums in a poorly ventilated shed near {equipment}. Two workers reported headaches. Vapour concentration was later measured at twice the workplace exposure limit.",
        ],
        "immediate": [
            "The line was not drained or depressurised before disconnection.",
            "Ventilation was inadequate for solvent transfer indoors.",
            "The sample valve was known to stick but had not been repaired.",
        ],
        "root": [
            "The task did not have a written procedure for line depressurisation before hose removal.",
            "The local exhaust ventilation in the shed had been out of service for three weeks without a risk assessment.",
            "Defect reports for the sample valve were closed without repair.",
        ],
        "factors": [
            "inadequate ventilation",
            "missing procedure",
            "defective equipment",
            "inadequate PPE",
            "time pressure",
        ],
        "conditions": [
            "Residual pressure in hose",
            "Ventilation fan out of service",
            "Sticking sample valve",
        ],
        "acts": [
            "Disconnected hose without checking pressure",
            "Worked without chemical gauntlets",
        ],
        "actual": [
            "Minor chemical burn to the forearm treated on site.",
            "Two workers with headaches, recovered after fresh air.",
            "No injury. Face shield contaminated.",
        ],
        "potential": [
            "Serious chemical burns or permanent eye damage.",
            "Loss of consciousness from solvent vapour.",
        ],
        "actions": [
            "Write a hose disconnection procedure requiring depressurisation and draining",
            "Repair the shed ventilation and prohibit indoor solvent transfer while it is out of service",
            "Replace the sample valve and review the defect closure process",
        ],
        "lessons": [
            "Assume every hose is under pressure until proven otherwise.",
            "Ventilation is a primary control, not an optional extra.",
        ],
    },
    "electrical_isolation": {
        "activity": "Electrical isolation (LOTO)",
        "hazard_category": "Electrical",
        "departments": ["Electrical", "Maintenance"],
        "types": ["near_miss", "injury"],
        "equipment": [
            "Motor M-220 on pump P-220",
            "MCC panel MCC-3 bucket 4B",
            "415 V distribution board DB-7",
            "Cooling fan motor CF-12",
        ],
        "events": [
            "An electrician began work on {equipment} in {area} believing it was isolated. A test-before-touch check showed the terminals were still live at 415 V. The wrong breaker had been locked out because of an outdated labelling scheme.",
            "{crew} removed a lock from {equipment} at shift change without completing the hand-over. The incoming electrician re-energised the motor while a mechanical fitter was still working on the coupling. The fitter had stepped away moments earlier.",
            "During fault finding on {equipment}, a technician's screwdriver slipped and caused a short circuit. An arc flash occurred. The technician was wearing arc-rated clothing and was not injured.",
        ],
        "immediate": [
            "The isolation point was not verified with a test-before-touch check before the lock was applied.",
            "A personal lock was removed without the owner present.",
            "Live work was carried out without a live-work permit.",
        ],
        "root": [
            "Panel labelling did not match the single-line diagram after a modification.",
            "The LOTO procedure did not cover shift hand-over of group isolations.",
            "Fault finding on energised equipment was treated as routine rather than permitted live work.",
        ],
        "factors": ["inadequate isolation", "poor labelling", "hand-over failure", "time pressure"],
        "conditions": ["Mislabelled breaker", "Exposed live terminals"],
        "acts": ["Removed another person's lock", "Skipped test-before-touch"],
        "actual": [
            "No injury. Work stopped when live voltage detected.",
            "No injury. Arc flash contained by arc-rated PPE.",
        ],
        "potential": [
            "Fatal electrocution.",
            "Severe arc-flash burns.",
            "Crush injury from unexpected start-up.",
        ],
        "actions": [
            "Re-label all MCC buckets against the current single-line diagram",
            "Add a group isolation hand-over step to the LOTO procedure",
            "Require test-before-touch for every isolation and record it on the isolation certificate",
        ],
        "lessons": [
            "A lock on the wrong breaker gives false confidence.",
            "Never remove another person's lock.",
        ],
    },
    "lifting": {
        "activity": "Lifting operations (crane)",
        "hazard_category": "Dropped objects",
        "departments": ["Maintenance", "Projects"],
        "types": ["near_miss", "property_damage", "injury"],
        "equipment": [
            "50 t mobile crane",
            "Overhead gantry crane OC-2",
            "Heat exchanger bundle E-104",
            "Chain block on monorail",
        ],
        "events": [
            "During a lift with the {equipment} in {area}, a sling slipped on the load and the load tilted. A rigger was standing beneath the suspended load at the time. The load was lowered safely and nobody was hurt.",
            "{crew} was lifting a valve with the {equipment}. A shackle pin had not been fully tightened and backed out, and the valve dropped about one metre onto the deck. The drop zone had been barriered and nobody was in it.",
            "The {equipment} was set up on ground that had recently been excavated and backfilled. One outrigger pad sank during the lift. The operator stopped the lift and lowered the load.",
        ],
        "immediate": [
            "A person was standing under a suspended load.",
            "The shackle pin was not secured.",
            "Ground bearing capacity was not assessed before crane set-up.",
        ],
        "root": [
            "The lift plan did not define an exclusion zone under the load path.",
            "Rigging inspection before the lift was not recorded.",
            "The lift plan template did not include a ground conditions check.",
        ],
        "factors": [
            "no exclusion zone",
            "inadequate lift plan",
            "rigging not inspected",
            "poor communication",
        ],
        "conditions": ["Soft backfilled ground", "Unsecured shackle pin"],
        "acts": ["Walked under suspended load", "Started lift without banksman signal"],
        "actual": [
            "No injury. Load lowered safely.",
            "Valve damaged after a one-metre drop.",
            "Minor bruising to a rigger's hand.",
        ],
        "potential": [
            "Fatal crush injury from a dropped load.",
            "Crane overturning onto live plant.",
        ],
        "actions": [
            "Mandate a lift plan with exclusion zone for every crane lift over 1 tonne",
            "Add a ground bearing assessment to the lift plan template",
            "Introduce a pre-lift rigging checklist signed by the appointed person",
        ],
        "lessons": [
            "Never stand under a suspended load.",
            "The ground under a crane is part of the lifting equipment.",
        ],
    },
    "work_at_height": {
        "activity": "Work at height (scaffold)",
        "hazard_category": "Falls from height",
        "departments": ["Maintenance", "Construction"],
        "types": ["near_miss", "injury"],
        "equipment": [
            "Scaffold at column C-301",
            "Mobile elevating work platform",
            "Pipe rack walkway",
            "Fixed ladder to tank roof",
        ],
        "events": [
            "A painter working from the {equipment} in {area} stepped back onto a section where a scaffold board had been removed. The painter's harness lanyard was attached and arrested the fall after about one metre.",
            "{crew} found that the {equipment} had a missing toe board and handrail on the top lift. The scaffold tag showed it had been inspected the previous week. A spanner dropped from the platform and landed near people below.",
            "A technician climbed the {equipment} carrying tools in one hand. Near the top, the technician lost grip and slid down two rungs before regaining a hold.",
        ],
        "immediate": [
            "A scaffold board had been removed without re-tagging the scaffold.",
            "Edge protection was incomplete on the working platform.",
            "Tools were carried by hand while climbing a ladder.",
        ],
        "root": [
            "Scaffold modifications were made by unqualified personnel without informing the scaffold supervisor.",
            "Weekly scaffold inspections did not include a check for alterations since the last inspection.",
            "No tool lanyard or tool bag requirement existed for ladder climbing.",
        ],
        "factors": [
            "unauthorised scaffold modification",
            "inadequate inspection",
            "dropped object controls missing",
        ],
        "conditions": ["Missing scaffold board", "Missing toe board and handrail"],
        "acts": ["Climbed ladder carrying tools", "Altered scaffold without authorisation"],
        "actual": [
            "Fall arrested by harness, no injury.",
            "Minor strain to the technician's shoulder.",
            "Dropped spanner, no injury.",
        ],
        "potential": [
            "Fatal fall from height.",
            "Serious head injury to a person below from a dropped object.",
        ],
        "actions": [
            "Restrict scaffold alterations to qualified scaffolders only",
            "Require 100% tie-off above 1.8 metres",
            "Provide tool lanyards and tool bags for all work at height",
        ],
        "lessons": [
            "A scaffold tag is only valid if nobody has changed the scaffold since.",
            "Keep three points of contact on ladders.",
        ],
    },
    "mechanical_maintenance": {
        "activity": "Mechanical maintenance",
        "hazard_category": "Stored energy",
        "departments": ["Mechanical", "Maintenance"],
        "types": ["injury", "near_miss", "property_damage"],
        "equipment": [
            "Centrifugal pump P-101",
            "Compressor K-2 coupling",
            "Control valve FV-3021",
            "Heat exchanger E-104 channel head",
        ],
        "events": [
            "A fitter loosened the bonnet bolts on {equipment} in {area}. The valve body still contained trapped pressure between two closed valves. The bonnet lifted suddenly and struck the fitter's hand.",
            "{crew} was replacing the mechanical seal on {equipment}. The pump had been isolated electrically but the discharge valve was passing. Hot product escaped when the seal housing was opened.",
            "While removing the guard from {equipment}, a technician's glove was caught by the shaft, which was still coasting down after shutdown. The technician pulled free with a minor abrasion.",
        ],
        "immediate": [
            "Trapped pressure was not vented before bolts were loosened.",
            "The discharge valve was passing and was not double-blocked.",
            "The guard was removed before the shaft had stopped.",
        ],
        "root": [
            "The isolation plan did not identify the trapped volume between two valves.",
            "Valve passing tests were not part of the pump isolation procedure.",
            "There was no rundown time or zero-speed check in the job plan.",
        ],
        "factors": ["incomplete isolation", "stored energy not identified", "time pressure"],
        "conditions": ["Trapped pressure", "Passing discharge valve", "Coasting shaft"],
        "acts": [
            "Opened equipment before verifying zero energy",
            "Removed guard before shaft stopped",
        ],
        "actual": [
            "Bruised hand, first aid only.",
            "Minor burn from hot product.",
            "Minor abrasion through glove.",
        ],
        "potential": [
            "Amputation or serious crush injury.",
            "Severe burns from hot hydrocarbon release.",
        ],
        "actions": [
            "Add a stored-energy identification step to all mechanical isolation plans",
            "Require double block and bleed for pumps handling hot hydrocarbons",
            "Add a zero-speed check before guard removal to the job plan template",
        ],
        "lessons": [
            "Isolation is not complete until zero energy is proven.",
            "A stopped motor does not mean a stopped shaft.",
        ],
    },
    "simops": {
        "activity": "Simultaneous operations (hot work and fuel transfer)",
        "hazard_category": "Fire and explosion",
        "departments": ["Operations", "Maintenance"],
        "types": ["near_miss", "fire"],
        "equipment": [
            "Diesel transfer line DL-4",
            "Truck loading bay LB-2",
            "Tank T-310 fill line",
            "Fuel bowser",
        ],
        "events": [
            "Welding was taking place near {equipment} in {area} while a diesel transfer was in progress at the same time in the same zone. Neither permit referred to the other activity. A vapour release at the transfer connection was detected by a fixed gas detector, and all work was stopped.",
            "{crew} started grinding at a pipe support while a fuel bowser was refuelling a generator about 8 metres away. The SIMOPS matrix prohibited this combination, but the two permits were issued by different authorities who did not compare schedules.",
        ],
        "immediate": [
            "Hot work and fuel transfer were carried out in the same zone at the same time.",
            "Permits for interacting activities were not cross-referenced.",
        ],
        "root": [
            "There was no single point of control for permits in the same area.",
            "The SIMOPS matrix existed but was not used during permit issue.",
        ],
        "factors": [
            "permits not cross-referenced",
            "SIMOPS matrix not applied",
            "poor communication between shifts",
        ],
        "conditions": ["Hydrocarbon vapour near ignition source"],
        "acts": [
            "Issued conflicting permits",
            "Started hot work without checking nearby activities",
        ],
        "actual": [
            "No injury. All work stopped on gas alarm.",
            "No injury. Activities stopped by supervisor.",
        ],
        "potential": [
            "Flash fire or explosion with multiple serious injuries.",
            "Major fire at the loading bay.",
        ],
        "actions": [
            "Establish a single permit control point per area with a daily SIMOPS review",
            "Require permits to list all interacting activities and cross-reference permit numbers",
            "Train permit issuers on the SIMOPS matrix",
        ],
        "lessons": [
            "Two safe jobs can be dangerous together.",
            "Permit issuers must see the whole picture of activities in an area.",
        ],
    },
    "fire": {
        "activity": "Process operations",
        "hazard_category": "Fire and explosion",
        "departments": ["Operations"],
        "types": ["fire", "property_damage"],
        "equipment": [
            "Pump P-330 seal",
            "Furnace F-1 burner front",
            "Hot oil line HO-7",
            "Electrical cabinet EC-14",
        ],
        "events": [
            "A small fire started at {equipment} in {area} after a seal failure released hot oil onto a hot surface. The fire was extinguished by operators using a fixed monitor within four minutes.",
            "Operators noticed flames at {equipment}. The deluge system activated automatically. Investigation found that oil-soaked lagging had auto-ignited.",
        ],
        "immediate": [
            "Hot oil contacted a surface above its auto-ignition temperature.",
            "Oil-soaked insulation was not replaced.",
        ],
        "root": [
            "The seal had exceeded its recommended service life with no condition monitoring.",
            "Insulation contamination was not included in routine inspections.",
        ],
        "factors": ["deferred maintenance", "inadequate inspection"],
        "conditions": ["Oil-soaked lagging", "Worn pump seal"],
        "acts": ["Deferred seal replacement"],
        "actual": [
            "Fire damage to pump and cabling; unit shut down for two days.",
            "Minor fire damage, no injuries.",
        ],
        "potential": ["Escalation to a major unit fire.", "Serious burns to operators."],
        "actions": [
            "Introduce vibration and seal condition monitoring on hot oil pumps",
            "Add oil-soaked insulation to the monthly inspection checklist",
        ],
        "lessons": [
            "Hot oil leaks can self-ignite without any spark.",
            "Contaminated insulation is a fire hazard.",
        ],
    },
    "gas_release": {
        "activity": "Line breaking",
        "hazard_category": "Toxic gas release",
        "departments": ["Operations", "Maintenance"],
        "types": ["gas_release", "near_miss", "injury"],
        "equipment": [
            "Sour gas line SG-12",
            "Flare knock-out drum V-901",
            "Amine regenerator overhead line",
            "Compressor suction strainer",
        ],
        "events": [
            "{crew} broke a flange on {equipment} in {area} after the line had been drained and purged. When the joint opened, H2S was released and personal monitors alarmed at 25 ppm. The crew evacuated upwind and nobody was harmed.",
            "During line breaking on {equipment}, residual liquid sprayed from the joint because a low-point drain was blocked. The crew had donned breathing apparatus as required and withdrew safely.",
        ],
        "immediate": [
            "The line had not been verified gas-free at the break point.",
            "A blocked low-point drain trapped liquid.",
        ],
        "root": [
            "The line-breaking procedure did not require a gas test at the break point itself.",
            "Drain points were not checked for blockage before opening.",
        ],
        "factors": ["inadequate gas testing", "incomplete draining", "procedure gap"],
        "conditions": ["Residual H2S in line", "Blocked low-point drain"],
        "acts": ["Opened flange before gas-free verification"],
        "actual": [
            "No injury. Crew evacuated upwind.",
            "Minor exposure symptoms, recovered fully.",
        ],
        "potential": ["Fatal H2S exposure.", "Multiple casualties downwind."],
        "actions": [
            "Require a gas test at the break point before first break of containment",
            "Add drain blockage checks to the line-breaking procedure",
            "Mandate breathing apparatus for first break on sour service lines",
        ],
        "lessons": [
            "Purged does not mean gas-free until tested.",
            "First break of containment is a high-risk moment.",
        ],
    },
    "environmental_spill": {
        "activity": "Fuel/chemical transfer",
        "hazard_category": "Environmental release",
        "departments": ["Operations", "Logistics"],
        "types": ["environmental", "near_miss"],
        "equipment": [
            "Road tanker unloading hose",
            "Bunded tank T-450",
            "Oily water separator OWS-1",
            "Drum store drain valve",
        ],
        "events": [
            "During unloading at {equipment} in {area}, a hose coupling failed and about 300 litres of diesel spilled. Most was contained by the bund, but some reached a surface water drain.",
            "{crew} found the drain valve on {equipment} open, and rainwater mixed with oil had escaped to the site drainage. The valve should have been locked closed.",
        ],
        "immediate": [
            "A hose coupling failed under pressure.",
            "A bund drain valve was left open and unlocked.",
        ],
        "root": [
            "Transfer hoses were not on a test and inspection schedule.",
            "The bund valve locking procedure was not enforced.",
        ],
        "factors": ["equipment not inspected", "procedure not followed"],
        "conditions": ["Worn hose coupling", "Open bund valve"],
        "acts": ["Left bund valve open"],
        "actual": [
            "300 litres of diesel spilled; small amount reached surface drain; regulator notified.",
            "Minor oily water release to site drainage.",
        ],
        "potential": ["Significant river pollution and regulatory prosecution."],
        "actions": [
            "Add transfer hoses to the six-monthly pressure test schedule",
            "Fit locks to all bund drain valves and include them in daily rounds",
            "Install drain covers at the unloading bay",
        ],
        "lessons": [
            "A bund only works if its valve is closed.",
            "Hoses wear out and need inspecting.",
        ],
    },
}

# ---------------------------------------------------------------- procedures
# Specific, checkable facts here power the Phase 3 retrieval questions.
PROCEDURES = [
    {
        "code": "SP-01",
        "title": "Hot Work Procedure",
        "format": "pdf",
        "sections": [
            (
                "Purpose",
                [
                    "This procedure sets the controls for hot work, including welding, cutting, grinding and any activity that produces sparks or flame, at Kestrel Bay Refinery (fictional)."
                ],
            ),
            (
                "Definitions",
                [
                    "Hot work: any work that can create a source of ignition. LEL: lower explosive limit, the lowest concentration of a flammable gas that can ignite. Fire watch: a trained person whose only duty is to watch for and extinguish fires."
                ],
            ),
            (
                "Permit Requirements",
                [
                    "All hot work in process areas requires a hot work permit issued by the area authority after a site visit. The permit is valid for one shift. Permits must list all other activities in the same area and their permit numbers."
                ],
            ),
            (
                "Gas Testing",
                [
                    "A gas test must be carried out immediately before hot work starts and repeated at least every two hours and after any break. Hot work must not start if flammable gas is above 0% LEL at the point of work. Continuous gas monitoring with an alarm set at 10% LEL is required for all hot work in process areas. Work stops immediately if the alarm sounds."
                ],
            ),
            (
                "Fire Precautions",
                [
                    "Combustible materials within 11 metres of the work must be removed or covered with fire blankets. Drains within 15 metres must be covered. Levels below grated floors must be inspected. A dedicated fire watch must remain in place during the work and for at least 60 minutes after the work ends."
                ],
            ),
            (
                "Simultaneous Operations",
                [
                    "Hot work must not take place in the same zone and at the same time as fuel transfer, chemical transfer or line breaking, unless a SIMOPS assessment has been approved by the Operations Manager."
                ],
            ),
            (
                "Responsibilities",
                [
                    "The area authority issues the permit. The performing authority ensures the controls are in place. The fire watch may not carry out any other task."
                ],
            ),
        ],
    },
    {
        "code": "SP-02",
        "title": "Confined Space Entry Procedure",
        "format": "docx",
        "sections": [
            (
                "Purpose",
                [
                    "This procedure covers entry into tanks, vessels, columns, pits and any enclosed space with limited access where hazardous atmospheres may occur."
                ],
            ),
            (
                "Atmospheric Testing",
                [
                    "The atmosphere must be tested before entry for oxygen, flammable gas, H2S and carbon monoxide. Entry is permitted only if oxygen is between 19.5% and 23.5%, flammable gas is below 1% LEL, H2S is below 5 ppm and carbon monoxide is below 25 ppm. Continuous four-gas monitoring is required for the whole duration of the entry."
                ],
            ),
            (
                "Isolation",
                [
                    "All lines into the space must be positively isolated by blinding or disconnection. The blind list must be signed off before the entry permit is issued. Valves alone are not acceptable isolation for confined space entry."
                ],
            ),
            (
                "Ventilation",
                [
                    "Mechanical ventilation must run continuously during entry. Spaces purged with nitrogen must be ventilated with air and re-tested before entry."
                ],
            ),
            (
                "Standby Attendant",
                [
                    "A dedicated standby attendant must remain at the entry point at all times and keep a log of entrants. The attendant must never enter the space to attempt a rescue."
                ],
            ),
            (
                "Rescue",
                [
                    "A written rescue plan is required before entry. Rescue equipment, including a tripod and winch where vertical access is involved, must be in place. Rescue drills are held quarterly."
                ],
            ),
        ],
    },
    {
        "code": "SP-03",
        "title": "Energy Isolation and Lockout/Tagout (LOTO) Procedure",
        "format": "pdf",
        "sections": [
            (
                "Purpose",
                [
                    "This procedure describes how to isolate electrical, mechanical, hydraulic, pneumatic and process energy before work, so that equipment cannot start or release energy unexpectedly."
                ],
            ),
            (
                "Isolation Steps",
                [
                    "Identify all energy sources using the single-line diagram and P&IDs. Isolate each source at its isolation point. Apply a personal lock and tag for every worker. Release or restrain stored energy. Verify zero energy with a test-before-touch check and a start attempt where safe."
                ],
            ),
            (
                "Group Isolation",
                [
                    "For large jobs a group lockbox may be used. Each worker applies a personal lock to the lockbox. At shift change, the outgoing and incoming isolation authorities must jointly verify the isolation before locks are transferred."
                ],
            ),
            (
                "Lock Removal",
                [
                    "A personal lock may only be removed by its owner. If the owner is not available, removal requires the written authorisation of the Electrical Supervisor after confirming the owner is off site and the equipment is safe."
                ],
            ),
            (
                "Electrical Isolation",
                [
                    "Electrical isolation must be at a point that provides a visible break or a locked-open breaker. Test-before-touch is mandatory on every conductor, using a proven voltage tester."
                ],
            ),
        ],
    },
    {
        "code": "SP-04",
        "title": "Working at Height Procedure",
        "format": "docx",
        "sections": [
            (
                "Scope",
                [
                    "This procedure applies to any work where a person could fall a distance liable to cause injury, including work on scaffolds, ladders, roofs and mobile elevating work platforms."
                ],
            ),
            (
                "Fall Protection",
                [
                    "Fall protection is required for all work above 1.8 metres. Collective protection such as guardrails takes priority over personal fall arrest. Where harnesses are used, 100% tie-off to a rated anchor point is required."
                ],
            ),
            (
                "Scaffolds",
                [
                    "Scaffolds must be erected, altered and dismantled only by qualified scaffolders. Scaffolds must be inspected before first use, every 7 days and after any alteration or severe weather. A green tag means the scaffold is safe to use; a red tag means do not use."
                ],
            ),
            (
                "Dropped Objects",
                [
                    "Tools used at height must be tethered. Toe boards are required on all working platforms. Exclusion zones must be set up below work at height."
                ],
            ),
            (
                "Ladders",
                [
                    "Ladders are for short-duration work only. Maintain three points of contact. Do not carry tools by hand while climbing; use a tool bag."
                ],
            ),
        ],
    },
    {
        "code": "SP-05",
        "title": "Lifting Operations Procedure",
        "format": "txt",
        "sections": [
            (
                "Purpose",
                [
                    "This procedure sets the minimum requirements for lifting operations using cranes, hoists and lifting accessories."
                ],
            ),
            (
                "Lift Categories",
                [
                    "Routine lifts under 1 tonne may use a generic lift plan. All lifts over 1 tonne, all tandem lifts and all lifts over live plant require a specific lift plan approved by the appointed person. Critical lifts over 80% of crane capacity require Engineering approval."
                ],
            ),
            (
                "Exclusion Zones",
                [
                    "An exclusion zone must be barriered under the load path. No person may stand or walk under a suspended load at any time."
                ],
            ),
            (
                "Rigging",
                [
                    "All lifting accessories must have a current inspection certificate, typically every 6 months. A pre-use check of slings, shackles and hooks is required before each lift. Shackle pins must be fully tightened and moused where required."
                ],
            ),
            (
                "Ground Conditions",
                [
                    "Ground bearing capacity must be assessed before mobile crane set-up. Outrigger mats must be used. Recently excavated or backfilled ground must not be used without an engineering assessment."
                ],
            ),
            (
                "Wind Limits",
                [
                    "Lifting must stop when wind speed exceeds the crane manufacturer's limit or 38 km/h for personnel baskets."
                ],
            ),
        ],
    },
    {
        "code": "SP-06",
        "title": "Gas Testing Procedure",
        "format": "pdf",
        "sections": [
            (
                "Purpose",
                [
                    "This procedure describes how gas testing is carried out for permits, confined space entry and hot work."
                ],
            ),
            (
                "Authorised Gas Testers",
                [
                    "Only trained and authorised gas testers may carry out gas tests for permits. Training is refreshed every 2 years."
                ],
            ),
            (
                "Detector Checks",
                [
                    "Portable gas detectors must be bump tested before each use and calibrated at least every 6 months. A detector that fails a bump test must not be used."
                ],
            ),
            (
                "Test Locations",
                [
                    "Tests must be taken at the point of work, at the break point for line breaking, and at the top, middle and bottom of confined spaces because gases stratify. H2S is heavier than air and collects in low points."
                ],
            ),
            (
                "Recording",
                [
                    "Results must be recorded on the permit with the time, location, readings and the tester's name. Gas tests must be repeated at least every 2 hours, after breaks and whenever conditions change."
                ],
            ),
            (
                "Action Levels",
                [
                    "Personal H2S monitors alarm at 5 ppm (low) and 10 ppm (high). On a high alarm, stop work, evacuate upwind and report. Flammable gas alarms are set at 10% LEL (low) and 20% LEL (high)."
                ],
            ),
        ],
    },
    {
        "code": "SP-07",
        "title": "Chemical Handling and Transfer Procedure",
        "format": "docx",
        "sections": [
            (
                "Scope",
                [
                    "This procedure applies to the handling, sampling and transfer of hazardous chemicals, including acids, caustic, amines and solvents."
                ],
            ),
            (
                "Before the Task",
                [
                    "Read the safety data sheet. Confirm the required PPE, which for acids and caustic includes a face shield over goggles, chemical gauntlets and a chemical-resistant apron. Confirm that the nearest safety shower and eyewash have been tested this week."
                ],
            ),
            (
                "Hose Connections",
                [
                    "Before disconnecting any hose, depressurise and drain the line and confirm zero pressure on the gauge. Stand to one side of the connection when breaking it."
                ],
            ),
            (
                "Ventilation",
                [
                    "Solvent transfer indoors is only allowed with working local exhaust ventilation. If ventilation is out of service, indoor transfer is prohibited."
                ],
            ),
            (
                "Spills",
                [
                    "Small spills must be contained with absorbent from the nearest spill kit. Any spill reaching a drain must be reported immediately to the control room and the Environmental Advisor."
                ],
            ),
        ],
    },
    {
        "code": "SP-08",
        "title": "Excavation and Ground Disturbance Procedure",
        "format": "txt",
        "sections": [
            (
                "Scope",
                [
                    "This procedure applies to any excavation, trenching, piling or ground penetration deeper than 300 mm."
                ],
            ),
            (
                "Permit and Survey",
                [
                    "An excavation permit is required. Before the permit is issued, drawings of buried services must be checked and the area scanned with a cable avoidance tool."
                ],
            ),
            (
                "Hand Digging",
                [
                    "Hand digging is required within 0.5 metres of any known or suspected buried service. Mechanical excavators must not be used within this distance."
                ],
            ),
            (
                "Excavation Support",
                [
                    "Excavations deeper than 1.2 metres must be shored, stepped or battered. Spoil must be kept at least 1 metre from the edge."
                ],
            ),
            (
                "Inspection",
                [
                    "Excavations must be inspected at the start of every shift and after heavy rain by a competent person."
                ],
            ),
        ],
    },
]

PERMITS = [
    {
        "code": "PTW-HW-2025-0412",
        "title": "Hot Work Permit PTW-HW-2025-0412 (example)",
        "format": "pdf",
        "fields": [
            ("Permit Type", "Hot work (welding)"),
            ("Site", "Kestrel Bay Refinery (fictional)"),
            ("Location", "Pipe rack PR-7, Crude Unit 1"),
            ("Valid", "07:00 to 19:00, single shift"),
            ("Gas Test", "0% LEL at 07:10, re-test due 09:10"),
            ("Continuous Monitoring", "Yes, alarm at 10% LEL"),
            ("Fire Watch", "Dedicated, to remain 60 minutes after completion"),
            ("Interacting Permits", "None in zone. Diesel transfer DL-4 suspended for duration"),
        ],
        "notes": [
            "Drains within 15 m covered. Grating below inspected and cleared of combustibles. Fire extinguisher and fire blanket at work site."
        ],
    },
    {
        "code": "PTW-CSE-2025-0198",
        "title": "Confined Space Entry Permit PTW-CSE-2025-0198 (example)",
        "format": "txt",
        "fields": [
            ("Permit Type", "Confined space entry"),
            ("Site", "Northmoor Gas Terminal (fictional)"),
            ("Space", "Slug catcher vessel V-205"),
            ("Isolation", "Blind list BL-205 signed off, 6 blinds fitted"),
            ("Gas Test", "O2 20.9%, LEL 0%, H2S 0 ppm, CO 0 ppm"),
            ("Monitoring", "Continuous four-gas"),
            ("Standby Attendant", "Dedicated attendant with entry log"),
            ("Rescue", "Tripod and winch in place, rescue team on standby"),
        ],
        "notes": ["Entry suspended if any reading leaves the permitted range."],
    },
    {
        "code": "EIC-2025-0077",
        "title": "Electrical Isolation Certificate EIC-2025-0077 (example)",
        "format": "docx",
        "fields": [
            ("Certificate Type", "Electrical isolation"),
            ("Site", "Halden Chemical Works (fictional)"),
            ("Equipment", "Motor M-220 on pump P-220"),
            ("Isolation Point", "MCC-3 bucket 4B, breaker locked open"),
            ("Test Before Touch", "Completed, 0 V on all phases"),
            ("Locks Applied", "Group lockbox GL-03, 3 personal locks"),
        ],
        "notes": [
            "Isolation verified jointly at shift change by outgoing and incoming isolation authorities."
        ],
    },
    {
        "code": "PTW-EX-2025-0033",
        "title": "Excavation Permit PTW-EX-2025-0033 (example)",
        "format": "txt",
        "fields": [
            ("Permit Type", "Excavation"),
            ("Site", "Kestrel Bay Refinery (fictional)"),
            ("Location", "South of Tank Farm B, new drain line"),
            ("Services Check", "Drawings checked, cable avoidance tool scan completed"),
            ("Depth", "Up to 1.5 m, trench shoring required"),
            ("Hand Dig Zone", "Within 0.5 m of 11 kV cable route"),
        ],
        "notes": ["Spoil to be kept 1 m from trench edge. Inspection at start of each shift."],
    },
]

JSAS = [
    {
        "title": "Job Safety Analysis: Replace Mechanical Seal on Pump P-101",
        "steps": [
            (
                "Isolate pump electrically and mechanically",
                "Unexpected start-up; stored pressure",
                "LOTO with test-before-touch; double block and bleed on suction and discharge",
                "Isolation Authority",
            ),
            (
                "Drain and vent pump casing",
                "Hot product release; H2S",
                "Verify zero pressure; gas test at drain; face shield",
                "Operator",
            ),
            (
                "Remove coupling guard",
                "Rotating shaft coasting",
                "Zero-speed check before removal",
                "Fitter",
            ),
            ("Replace seal", "Manual handling; pinch points", "Use lifting aid; gloves", "Fitter"),
            (
                "Reinstate and test",
                "Leak on start-up",
                "Leak test before return to service",
                "Operator",
            ),
        ],
    },
    {
        "title": "Job Safety Analysis: Internal Inspection of Storage Tank T-101",
        "steps": [
            (
                "Isolate and blind all tank connections",
                "Product ingress",
                "Positive isolation by blinding; blind list sign-off",
                "Isolation Authority",
            ),
            (
                "Ventilate and gas test",
                "Oxygen deficiency; flammable atmosphere; H2S",
                "Continuous ventilation; four-gas test top, middle and bottom",
                "Gas Tester",
            ),
            (
                "Enter tank",
                "Asphyxiation; slips",
                "Entry permit; continuous monitoring; dedicated standby attendant",
                "Entrant",
            ),
            (
                "Remove sludge",
                "H2S release when disturbed",
                "Continuous H2S monitoring; breathing apparatus on standby",
                "Contractor",
            ),
        ],
    },
    {
        "title": "Job Safety Analysis: Crane Lift of Heat Exchanger Bundle E-104",
        "steps": [
            (
                "Prepare lift plan",
                "Overload; crane overturn",
                "Specific lift plan approved by appointed person; ground bearing assessment",
                "Appointed Person",
            ),
            (
                "Set up crane",
                "Soft ground; overhead lines",
                "Outrigger mats; check for buried services and overhead obstructions",
                "Crane Operator",
            ),
            (
                "Rig load",
                "Dropped load",
                "Inspect slings and shackles; secure shackle pins",
                "Rigger",
            ),
            (
                "Lift and land bundle",
                "Struck by load; person under load",
                "Barriered exclusion zone; banksman signals; tag lines",
                "Banksman",
            ),
        ],
    },
    {
        "title": "Job Safety Analysis: Scaffold Erection at Flare Header",
        "steps": [
            ("Set out base", "Uneven ground", "Base plates and sole boards", "Scaffolder"),
            (
                "Erect lifts",
                "Fall from height",
                "Harness with 100% tie-off above 1.8 m; guardrails installed as erected",
                "Scaffolder",
            ),
            (
                "Install boards and toe boards",
                "Dropped objects",
                "Tool lanyards; exclusion zone below",
                "Scaffolder",
            ),
            (
                "Inspect and tag",
                "Use of incomplete scaffold",
                "Inspection by scaffold supervisor; green tag only when complete",
                "Scaffold Supervisor",
            ),
        ],
    },
]

# ---------------------------------------------------------------- org B (isolation test set)
ORG_B_SITE = "Ridgeway Polymer Plant (fictional)"
ORG_B_INCIDENTS = [
    (
        "RW-0001",
        "mechanical_maintenance",
        "Pelletizer cutter hub PZ-1",
        "A pelletizer cutter hub was opened while the extruder melt pump was still pressurised. Molten polymer was ejected and struck a technician's sleeve.",
    ),
    (
        "RW-0002",
        "chemical_handling",
        "Polymer reactor R-7 catalyst feed",
        "A catalyst feed line at polymer reactor R-7 was disconnected without purging. A small amount of pyrophoric catalyst ignited on contact with air.",
    ),
    (
        "RW-0003",
        "work_at_height",
        "Silo S-3 top platform",
        "A worker on the silo S-3 top platform found the handrail gate unlatched. No fall occurred.",
    ),
]
