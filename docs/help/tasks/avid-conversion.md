# Converting an Avid project

**File ▸ Import ▸ Avid project…** brings an Avid project into editbrain as a project of its own: its bins, clips, subclips, groups and sequences, and its media in an editbrain library. The Avid project and its media are only ever read; nothing is written beside them. The converter is set up once on a machine (scripts/avid_setup.sh); until it is, the window says so.

## Choosing what comes over

- **Avid project:** the folder with its .avp and bins.
- **Its media:** the folders its media is in. Every folder holding Avid MediaFiles beside and above the project is filled in; **Add…** and **Remove** change the list.
- **Bring in:** the **Whole project**, or **Chosen bins** (**Choose bins…**, with a box to find them by name). Each bin brings the bins its clips and sequences need, whole, so nothing it uses is left behind.
- **Its name**, **in** a project folder (**Add a folder…** for another), and the **Library** its media goes in, a media location (**Add a place…**).
- **Media files:** asked plainly, with what each choice costs said under it. **Use where it is** leaves Avid's picture and sound files where they are: the project plays only while the shares named are connected, and taken elsewhere without them its clips are offline. The conversion still reads every file, for waveforms and for the transcripts and faces asked for, which takes hours on a feature. **Copy into the library** copies Avid's picture and sound files in unchanged as the conversion runs, so the project plays without the Avid media and that media can be archived; once Look has run it says how many gigabytes, how much room the library's place has, and about how long the copy adds to that, from a short copy timed between the two. A copy with no room for it is refused. The Project media tab says how many files a library uses outside its own folder and can bring them in later.
- **Transcribe** and **Find faces**, as the files come in: each batch of files is transcribed and read for faces as it comes in, in the background, so the project is searchable by its words and people when the conversion ends.

An editbrain project or library inside the Avid project or its media is refused.

## Look, then Convert

**Look** reads what the conversion would bring in and says what it takes: files, GB, any missing, and how many clips, sequences and bins. The first look at a set of media folders reads every media file's header, which takes a while; later looks only check what changed. A bin with nothing in it says there is nothing to convert.

**Convert** opens the new project and fills it in the background: the activity at the right of the status bar says how far it is, how fast it is going and about how long is left (media files first, then the sequences), and you can watch the bins fill. One conversion runs at a time. At the end editbrain offers the report, which says what came over and what was left out.

## What doesn't come over

Each place something couldn't be brought over has a marker in the sequence, the item kept where it was:

- **Red:** a clip whose media is missing or offline ("Missing: …", "Offline: …").
- **Magenta:** an Avid effect editbrain doesn't make ("Avid: …"), a transition not made, a graphic.

Speed changes come over as speeds. Converting again into the same project adds only what is missing, never anything twice.

See also [Bringing in media](help:task/ingesting), [Projects and saving](help:task/projects).
