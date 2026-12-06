//! The AAF object model's ids editbrain uses: classes, properties (pid and name: a
//! property is kept under a name made from both) and the definitions in a file's
//! Dictionary. From the AAF specification's baseline model, as pyaaf2's
//! aaf2/model/*.py lists it.

use super::store::{Auid, auid};

// Classes.
pub const ROOT: Auid = auid("b3b398a5-1c90-11d4-8053-080036210804");
pub const INTERCHANGE_OBJECT: Auid = auid("0d010101-0101-0100-060e-2b3402060101");
pub const COMPONENT: Auid = auid("0d010101-0101-0200-060e-2b3402060101");
pub const SEGMENT: Auid = auid("0d010101-0101-0300-060e-2b3402060101");
pub const EDGECODE: Auid = auid("0d010101-0101-0400-060e-2b3402060101");
pub const ESSENCE_GROUP: Auid = auid("0d010101-0101-0500-060e-2b3402060101");
pub const EVENT: Auid = auid("0d010101-0101-0600-060e-2b3402060101");
pub const COMMENT_MARKER: Auid = auid("0d010101-0101-0800-060e-2b3402060101");
pub const FILLER: Auid = auid("0d010101-0101-0900-060e-2b3402060101");
pub const OPERATION_GROUP: Auid = auid("0d010101-0101-0a00-060e-2b3402060101");
pub const NESTED_SCOPE: Auid = auid("0d010101-0101-0b00-060e-2b3402060101");
pub const PULLDOWN: Auid = auid("0d010101-0101-0c00-060e-2b3402060101");
pub const SCOPE_REFERENCE: Auid = auid("0d010101-0101-0d00-060e-2b3402060101");
pub const SELECTOR: Auid = auid("0d010101-0101-0e00-060e-2b3402060101");
pub const SEQUENCE: Auid = auid("0d010101-0101-0f00-060e-2b3402060101");
pub const SOURCE_REFERENCE: Auid = auid("0d010101-0101-1000-060e-2b3402060101");
pub const SOURCE_CLIP: Auid = auid("0d010101-0101-1100-060e-2b3402060101");
pub const TIMECODE: Auid = auid("0d010101-0101-1400-060e-2b3402060101");
pub const TRANSITION: Auid = auid("0d010101-0101-1700-060e-2b3402060101");
pub const CONTENT_STORAGE: Auid = auid("0d010101-0101-1800-060e-2b3402060101");
pub const CONTROL_POINT: Auid = auid("0d010101-0101-1900-060e-2b3402060101");
pub const DEFINITION_OBJECT: Auid = auid("0d010101-0101-1a00-060e-2b3402060101");
pub const DATA_DEFINITION: Auid = auid("0d010101-0101-1b00-060e-2b3402060101");
pub const OPERATION_DEFINITION: Auid = auid("0d010101-0101-1c00-060e-2b3402060101");
pub const PARAMETER_DEFINITION: Auid = auid("0d010101-0101-1d00-060e-2b3402060101");
pub const CONTAINER_DEFINITION: Auid = auid("0d010101-0101-2000-060e-2b3402060101");
pub const INTERPOLATION_DEFINITION: Auid = auid("0d010101-0101-2100-060e-2b3402060101");
pub const DICTIONARY: Auid = auid("0d010101-0101-2200-060e-2b3402060101");
pub const ESSENCE_DATA: Auid = auid("0d010101-0101-2300-060e-2b3402060101");
pub const ESSENCE_DESCRIPTOR: Auid = auid("0d010101-0101-2400-060e-2b3402060101");
pub const FILE_DESCRIPTOR: Auid = auid("0d010101-0101-2500-060e-2b3402060101");
pub const DIGITAL_IMAGE_DESCRIPTOR: Auid = auid("0d010101-0101-2700-060e-2b3402060101");
pub const CDCI_DESCRIPTOR: Auid = auid("0d010101-0101-2800-060e-2b3402060101");
pub const WAVE_DESCRIPTOR: Auid = auid("0d010101-0101-2c00-060e-2b3402060101");
pub const TAPE_DESCRIPTOR: Auid = auid("0d010101-0101-2e00-060e-2b3402060101");
pub const HEADER: Auid = auid("0d010101-0101-2f00-060e-2b3402060101");
pub const IDENTIFICATION: Auid = auid("0d010101-0101-3000-060e-2b3402060101");
pub const LOCATOR: Auid = auid("0d010101-0101-3100-060e-2b3402060101");
pub const NETWORK_LOCATOR: Auid = auid("0d010101-0101-3200-060e-2b3402060101");
pub const TEXT_LOCATOR: Auid = auid("0d010101-0101-3300-060e-2b3402060101");
pub const MOB: Auid = auid("0d010101-0101-3400-060e-2b3402060101");
pub const COMPOSITION_MOB: Auid = auid("0d010101-0101-3500-060e-2b3402060101");
pub const MASTER_MOB: Auid = auid("0d010101-0101-3600-060e-2b3402060101");
pub const SOURCE_MOB: Auid = auid("0d010101-0101-3700-060e-2b3402060101");
pub const MOB_SLOT: Auid = auid("0d010101-0101-3800-060e-2b3402060101");
pub const EVENT_MOB_SLOT: Auid = auid("0d010101-0101-3900-060e-2b3402060101");
pub const STATIC_MOB_SLOT: Auid = auid("0d010101-0101-3a00-060e-2b3402060101");
pub const TIMELINE_MOB_SLOT: Auid = auid("0d010101-0101-3b00-060e-2b3402060101");
pub const PARAMETER: Auid = auid("0d010101-0101-3c00-060e-2b3402060101");
pub const CONSTANT_VALUE: Auid = auid("0d010101-0101-3d00-060e-2b3402060101");
pub const VARYING_VALUE: Auid = auid("0d010101-0101-3e00-060e-2b3402060101");
pub const TAGGED_VALUE: Auid = auid("0d010101-0101-3f00-060e-2b3402060101");
pub const DESCRIPTIVE_MARKER: Auid = auid("0d010101-0101-4100-060e-2b3402060101");
pub const SOUND_DESCRIPTOR: Auid = auid("0d010101-0101-4200-060e-2b3402060101");
pub const PCM_DESCRIPTOR: Auid = auid("0d010101-0101-4800-060e-2b3402060101");
pub const PHYSICAL_DESCRIPTOR: Auid = auid("0d010101-0101-4900-060e-2b3402060101");
pub const IMPORT_DESCRIPTOR: Auid = auid("0d010101-0101-4a00-060e-2b3402060101");

/// The baseline classes' parents, for a file whose MetaDictionary leaves them out.
pub fn baseline_parent(c: &Auid) -> Option<&'static Auid> {
    const PARENTS: &[(Auid, Auid)] = &[
        (COMPONENT, INTERCHANGE_OBJECT),
        (SEGMENT, COMPONENT),
        (EDGECODE, SEGMENT),
        (ESSENCE_GROUP, SEGMENT),
        (EVENT, SEGMENT),
        (COMMENT_MARKER, EVENT),
        (DESCRIPTIVE_MARKER, COMMENT_MARKER),
        (FILLER, SEGMENT),
        (OPERATION_GROUP, SEGMENT),
        (NESTED_SCOPE, SEGMENT),
        (PULLDOWN, SEGMENT),
        (SCOPE_REFERENCE, SEGMENT),
        (SELECTOR, SEGMENT),
        (SEQUENCE, SEGMENT),
        (SOURCE_REFERENCE, SEGMENT),
        (SOURCE_CLIP, SOURCE_REFERENCE),
        (TIMECODE, SEGMENT),
        (TRANSITION, COMPONENT),
        (MOB, INTERCHANGE_OBJECT),
        (COMPOSITION_MOB, MOB),
        (MASTER_MOB, MOB),
        (SOURCE_MOB, MOB),
        (MOB_SLOT, INTERCHANGE_OBJECT),
        (EVENT_MOB_SLOT, MOB_SLOT),
        (STATIC_MOB_SLOT, MOB_SLOT),
        (TIMELINE_MOB_SLOT, MOB_SLOT),
        (ESSENCE_DESCRIPTOR, INTERCHANGE_OBJECT),
        (FILE_DESCRIPTOR, ESSENCE_DESCRIPTOR),
        (DIGITAL_IMAGE_DESCRIPTOR, FILE_DESCRIPTOR),
        (CDCI_DESCRIPTOR, DIGITAL_IMAGE_DESCRIPTOR),
        (SOUND_DESCRIPTOR, FILE_DESCRIPTOR),
        (PCM_DESCRIPTOR, SOUND_DESCRIPTOR),
        (WAVE_DESCRIPTOR, FILE_DESCRIPTOR),
        (PHYSICAL_DESCRIPTOR, ESSENCE_DESCRIPTOR),
        (IMPORT_DESCRIPTOR, PHYSICAL_DESCRIPTOR),
        (TAPE_DESCRIPTOR, ESSENCE_DESCRIPTOR),
        (LOCATOR, INTERCHANGE_OBJECT),
        (NETWORK_LOCATOR, LOCATOR),
        (TEXT_LOCATOR, LOCATOR),
        (PARAMETER, INTERCHANGE_OBJECT),
        (CONSTANT_VALUE, PARAMETER),
        (VARYING_VALUE, PARAMETER),
    ];
    PARENTS.iter().find(|(k, _)| k == c).map(|(_, p)| p)
}

// Properties: (pid, name).
pub type Prop = (u16, &'static str);
pub const P_ROOT_METADICT: Prop = (0x0001, "MetaDictionary");
pub const P_ROOT_HEADER: Prop = (0x0002, "Header");

pub const P_DATADEF: Prop = (0x0201, "DataDefinition");
pub const P_LENGTH: Prop = (0x0202, "Length");
pub const P_COMP_USER_COMMENTS: Prop = (0x0204, "UserComments");
pub const P_COMP_ATTRIBUTES: Prop = (0x0205, "Attributes");
pub const P_CHOICES: Prop = (0x0501, "Choices");
pub const P_POSITION: Prop = (0x0601, "Position");
pub const P_COMMENT: Prop = (0x0602, "Comment");
pub const P_OPERATION: Prop = (0x0b01, "Operation");
pub const P_INPUT_SEGMENTS: Prop = (0x0b02, "InputSegments");
pub const P_PARAMETERS: Prop = (0x0b03, "Parameters");
pub const P_NESTED_SLOTS: Prop = (0x0c01, "Slots");
pub const P_PULLDOWN_INPUT: Prop = (0x0d01, "InputSegment");
pub const P_SELECTED: Prop = (0x0f01, "Selected");
pub const P_ALTERNATES: Prop = (0x0f02, "Alternates");
pub const P_COMPONENTS: Prop = (0x1001, "Components");
pub const P_SOURCE_ID: Prop = (0x1101, "SourceID");
pub const P_SOURCE_SLOT_ID: Prop = (0x1102, "SourceMobSlotID");
pub const P_START_TIME: Prop = (0x1201, "StartTime");
pub const P_TC_START: Prop = (0x1501, "Start");
pub const P_TC_FPS: Prop = (0x1502, "FPS");
pub const P_TC_DROP: Prop = (0x1503, "Drop");
pub const P_TRANSITION_OPGROUP: Prop = (0x1801, "OperationGroup");
pub const P_CUT_POINT: Prop = (0x1802, "CutPoint");
pub const P_MOBS: Prop = (0x1901, "Mobs");
pub const P_ESSENCE_DATA: Prop = (0x1902, "EssenceData");
pub const P_CP_VALUE: Prop = (0x1a02, "Value");
pub const P_CP_TIME: Prop = (0x1a03, "Time");
pub const P_DEF_ID: Prop = (0x1b01, "Identification");
pub const P_DEF_NAME: Prop = (0x1b02, "Name");
pub const P_DEF_DESCRIPTION: Prop = (0x1b03, "Description");
pub const P_OPDEF_DATADEF: Prop = (0x1e01, "DataDefinition");
pub const P_OPDEF_TIMEWARP: Prop = (0x1e02, "IsTimeWarp");
pub const P_OPDEF_CATEGORY: Prop = (0x1e06, "OperationCategory");
pub const P_OPDEF_INPUTS: Prop = (0x1e07, "NumberInputs");
pub const P_OPDEF_BYPASS: Prop = (0x1e08, "Bypass");
pub const P_OPDEF_PARAMS: Prop = (0x1e09, "ParametersDefined");
pub const P_PARAMDEF_TYPE: Prop = (0x1f01, "Type");
pub const P_PARAMDEF_UNITS: Prop = (0x1f03, "DisplayUnits");
pub const P_OPERATION_DEFS: Prop = (0x2603, "OperationDefinitions");
pub const P_PARAMETER_DEFS: Prop = (0x2604, "ParameterDefinitions");
pub const P_DATA_DEFS: Prop = (0x2605, "DataDefinitions");
pub const P_CONTAINER_DEFS: Prop = (0x2608, "ContainerDefinitions");
pub const P_INTERPOLATION_DEFS: Prop = (0x2609, "InterpolationDefinitions");
pub const P_ED_MOB_ID: Prop = (0x2701, "MobID");
pub const P_ED_DATA: Prop = (0x2702, "Data");
pub const P_LOCATOR: Prop = (0x2f01, "Locator");
pub const P_SAMPLE_RATE: Prop = (0x3001, "SampleRate");
pub const P_FD_LENGTH: Prop = (0x3002, "Length");
pub const P_CONTAINER_FORMAT: Prop = (0x3004, "ContainerFormat");
pub const P_STORED_HEIGHT: Prop = (0x3202, "StoredHeight");
pub const P_STORED_WIDTH: Prop = (0x3203, "StoredWidth");
pub const P_FRAME_LAYOUT: Prop = (0x320c, "FrameLayout");
pub const P_VIDEO_LINE_MAP: Prop = (0x320d, "VideoLineMap");
pub const P_ASPECT: Prop = (0x320e, "ImageAspectRatio");
pub const P_COMPONENT_WIDTH: Prop = (0x3301, "ComponentWidth");
pub const P_H_SUBSAMPLING: Prop = (0x3302, "HorizontalSubsampling");
pub const P_WAVE_SUMMARY: Prop = (0x3801, "Summary");
pub const P_BYTE_ORDER: Prop = (0x3b01, "ByteOrder");
pub const P_HEADER_MODIFIED: Prop = (0x3b02, "LastModified");
pub const P_CONTENT: Prop = (0x3b03, "Content");
pub const P_DICTIONARY: Prop = (0x3b04, "Dictionary");
pub const P_VERSION: Prop = (0x3b05, "Version");
pub const P_IDENTIFICATION_LIST: Prop = (0x3b06, "IdentificationList");
pub const P_OBJECT_MODEL_VERSION: Prop = (0x3b07, "ObjectModelVersion");
pub const P_OPERATIONAL_PATTERN: Prop = (0x3b09, "OperationalPattern");
pub const P_COMPANY: Prop = (0x3c01, "CompanyName");
pub const P_PRODUCT: Prop = (0x3c02, "ProductName");
pub const P_PRODUCT_VERSION_STRING: Prop = (0x3c04, "ProductVersionString");
pub const P_PRODUCT_ID: Prop = (0x3c05, "ProductID");
pub const P_ID_DATE: Prop = (0x3c06, "Date");
pub const P_PLATFORM: Prop = (0x3c08, "Platform");
pub const P_GENERATION: Prop = (0x3c09, "GenerationAUID");
pub const P_QUANTIZATION: Prop = (0x3d01, "QuantizationBits");
pub const P_AUDIO_RATE: Prop = (0x3d03, "AudioSamplingRate");
pub const P_CHANNELS: Prop = (0x3d07, "Channels");
pub const P_AVERAGE_BPS: Prop = (0x3d09, "AverageBPS");
pub const P_BLOCK_ALIGN: Prop = (0x3d0a, "BlockAlign");
pub const P_URL: Prop = (0x4001, "URLString");
pub const P_TEXT_LOCATOR_NAME: Prop = (0x4101, "Name");
pub const P_MOB_ID: Prop = (0x4401, "MobID");
pub const P_MOB_NAME: Prop = (0x4402, "Name");
pub const P_SLOTS: Prop = (0x4403, "Slots");
pub const P_MOB_MODIFIED: Prop = (0x4404, "LastModified");
pub const P_MOB_CREATED: Prop = (0x4405, "CreationTime");
pub const P_MOB_USER_COMMENTS: Prop = (0x4406, "UserComments");
pub const P_USAGE: Prop = (0x4408, "UsageCode");
pub const P_MOB_ATTRIBUTES: Prop = (0x4409, "Attributes");
pub const P_ESSENCE_DESCRIPTION: Prop = (0x4701, "EssenceDescription");
pub const P_SLOT_ID: Prop = (0x4801, "SlotID");
pub const P_SLOT_NAME: Prop = (0x4802, "SlotName");
pub const P_SEGMENT: Prop = (0x4803, "Segment");
pub const P_TRACK_NUMBER: Prop = (0x4804, "PhysicalTrackNumber");
pub const P_EVENT_EDIT_RATE: Prop = (0x4901, "EditRate");
pub const P_EDIT_RATE: Prop = (0x4b01, "EditRate");
pub const P_ORIGIN: Prop = (0x4b02, "Origin");
pub const P_PARAM_DEFINITION: Prop = (0x4c01, "Definition");
pub const P_CONSTANT_VALUE: Prop = (0x4d01, "Value");
pub const P_INTERPOLATION: Prop = (0x4e01, "Interpolation");
pub const P_POINT_LIST: Prop = (0x4e02, "PointList");
pub const P_TAG_NAME: Prop = (0x5001, "Name");
pub const P_TAG_VALUE: Prop = (0x5003, "Value");
pub const P_DESCRIBED_SLOTS: Prop = (0x6102, "DescribedSlots");

/// The MetaDictionary's TypeDefinition Identification (a weak reference's key).
pub const PID_TYPEDEF_ID: u16 = 0x0005;

// Types (for indirect values and ParameterDefinitions).
pub const T_INT32: Auid = auid("01010700-0000-0000-060e-2b3401040101");
pub const T_INT64: Auid = auid("01010800-0000-0000-060e-2b3401040101");
pub const T_UINT32: Auid = auid("01010300-0000-0000-060e-2b3401040101");
pub const T_RATIONAL: Auid = auid("03010100-0000-0000-060e-2b3401040101");
pub const T_STRING: Auid = auid("01100200-0000-0000-060e-2b3401040101");

// Definitions.
pub const DD_PICTURE: Auid = auid("01030202-0100-0000-060e-2b3404010101");
pub const DD_SOUND: Auid = auid("01030202-0200-0000-060e-2b3404010101");
pub const DD_LEGACY_PICTURE: Auid = auid("6f3c8ce1-6cef-11d2-807d-006008143e6f");
pub const DD_LEGACY_SOUND: Auid = auid("78e1ebe1-6cef-11d2-807d-006008143e6f");
pub const DD_TIMECODE: Auid = auid("01030201-0100-0000-060e-2b3404010101");
pub const DD_LEGACY_TIMECODE: Auid = auid("7f275e81-77e5-11d2-807f-006008143e6f");
pub const DD_DESCRIPTIVE: Auid = auid("01030201-1000-0000-060e-2b3404010101");
pub const DD_PICTURE_WITH_MATTE: Auid = auid("05cba732-1daa-11d3-80ad-006008143e6f");

pub const CD_AAF: Auid = auid("4313b571-d8ba-11d2-809b-006008143e6f");
pub const CD_EXTERNAL: Auid = auid("4313b572-d8ba-11d2-809b-006008143e6f");

pub const OP_VIDEO_DISSOLVE: Auid = auid("0c3bea40-fc05-11d2-8a29-0050040ef7d2");
pub const OP_SMPTE_WIPE: Auid = auid("0c3bea44-fc05-11d2-8a29-0050040ef7d2");
pub const OP_FADE_TO_BLACK: Auid = auid("0c3bea43-fc05-11d2-8a29-0050040ef7d2");
pub const OP_MONO_AUDIO_DISSOLVE: Auid = auid("0c3bea41-fc05-11d2-8a29-0050040ef7d2");
pub const OP_STEREO_AUDIO_DISSOLVE: Auid = auid("0c3bea42-fc05-11d2-8a29-0050040ef7d2");
pub const OP_TWO_PARAM_AUDIO_DISSOLVE: Auid = auid("2311bd90-b5da-4285-aa3a-8552848779b3");
pub const OP_SPEED_CONTROL: Auid = auid("9d2ea890-0968-11d3-8a38-0050040ef7d2");
pub const OP_REPEAT: Auid = auid("9d2ea891-0968-11d3-8a38-0050040ef7d2");
pub const OP_MONO_AUDIO_GAIN: Auid = auid("9d2ea894-0968-11d3-8a38-0050040ef7d2");
pub const OP_STEREO_AUDIO_GAIN: Auid = auid("9d2ea895-0968-11d3-8a38-0050040ef7d2");
pub const OP_MONO_AUDIO_PAN: Auid = auid("9d2ea893-0968-11d3-8a38-0050040ef7d2");
pub const OP_SUBMASTER: Auid = auid("f1db0f3d-8d64-11d3-80df-006008143e6f");

pub const PD_LEVEL: Auid = auid("e4962320-2267-11d3-8a4c-0050040ef7d2");
pub const PD_AMPLITUDE: Auid = auid("e4962321-2267-11d3-8a4c-0050040ef7d2");
pub const PD_PAN: Auid = auid("e4962322-2267-11d3-8a4c-0050040ef7d2");
pub const PD_SPEED_RATIO: Auid = auid("72559a80-24d7-11d3-8a50-0050040ef7d2");

pub const ID_LINEAR: Auid = auid("5b6c85a4-0ede-11d3-80a9-006008143e6f");
pub const ID_CONSTANT: Auid = auid("5b6c85a5-0ede-11d3-80a9-006008143e6f");

pub const USAGE_TOP_LEVEL: Auid = auid("0d010102-0101-0700-060e-2b3404010101");
pub const USAGE_LOWER_LEVEL: Auid = auid("0d010102-0101-0800-060e-2b3404010101");
pub const USAGE_SUBCLIP: Auid = auid("0d010102-0101-0500-060e-2b3404010101");

pub const OPERATION_CATEGORY_EFFECT: Auid = auid("0d010102-0101-0100-060e-2b3404010101");
pub const OPERATIONAL_PATTERN_EDIT: Auid = auid("0d011201-0100-0000-060e-2b3404010105");
/// editbrain's own, for the Identification of files it writes.
pub const PRODUCT_ID: Auid = auid("6c0a8d2e-31f4-4b8e-9c55-0e6d7a1b2c3d");

/// A data definition's kind: picture, sound, timecode or something else.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Essence {
    Picture,
    Sound,
    Timecode,
    Other,
}

pub fn media_of(dd: &Auid) -> Essence {
    match *dd {
        DD_PICTURE | DD_LEGACY_PICTURE | DD_PICTURE_WITH_MATTE => Essence::Picture,
        DD_SOUND | DD_LEGACY_SOUND => Essence::Sound,
        DD_TIMECODE | DD_LEGACY_TIMECODE => Essence::Timecode,
        _ => Essence::Other,
    }
}
