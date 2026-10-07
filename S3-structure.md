szid = site + sample + N1of2 (slide-zone id, the location of certain imagery)
ffid = slide-zone-id + zoom + version  (version ffid metadata  includes instrument, timestamp, pixel-size)

roiid = ffid + roi-number   (identifier for small region withing of ffid image)
objid = szid + roi-number (physical fossil identifier) if on rare occasion there's two inseperable objects in one roi, obj-id gets an additional A or B designator after roi-number.


fullframes/{site}/{szid}/
    {ffid}.png                <-- if multiple versions, they coexist at top-level under slide-zone id
    {ffid}.heightmap.npy
    {ffid}.labelstudio.webp
    {ffid}.zarr/

  special/{objid}/          <-- special now doesn't care about ffid version numbers
      highres.png               this is for one-off non-object-detected highres object scans
      heightmap.npy


rois/{site}/{szid}/

    database/{objid}/      <-- we typically dont want duplicate objects from different imagery
        {roiid}.chip.png
        {roiid}A.mask.png    <-- will only ever be A -or- B (if applicable)
        {roiid}A.masked.png      because parent obj-id folder differentiates
        {roiid}A.masked3d.npy 

    revisions/{roiid}/{roi_revision_id}/  <-- roiid allows for small variations in bbox size, revision-id DOES NOT
        {roiid}.{roi_revision_id}.chip.png
        masks/{mask_revision_id}/
            {roiid}.{mask_revision_id}.mask.png   <-- gets {roiid}A... and {roiid}B... if relevant
            {roiid}.{mask_revision_id}.masked.png
            {roiid}.{mask_revision_id}.masked3d.npy
            
NOTE 1:
    Candidate for ffid version usage
    dsdp596 hull (3d-data bad, has annotations)
    dsdp596 harvard-keyence (3d data good, no annotations)
    filenames different, but let's standardize to site - sample - image - version

    Later/one-day: good exercise for obj matching and for finding missing teeth after cross country travel. 
 
 
NOTE 2:
A physical slide may have multiple samples and imagery. We don't track that here.
But for a given sample, we do track different slide zones, eg N1of2, N2of2 for when the sample uses two holes of a slide). If the slide has another sample, the slide zone may be N1of1, but no conflict because sample id is different. We don't actuall track the physical slides here though. 

