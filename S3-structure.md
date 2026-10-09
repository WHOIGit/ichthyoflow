ssid = site + sample + N1of2 (slide-section-id, the section of a slide filled by one sample; NkofX is ordinal per sample, overflowing hole to hole)
ffid = slide-section-id + zoom + version  (version ffid metadata ties to instrument, timestamp, pixel-size)

roiid = ffid + roi-number   (identifier for small region withing of ffid image)
objid = ssid + roi-number (physical fossil identifier) if on rare occasion there's two inseperable objects in one roi, disambiguated from roiid with mask_hash as needed.


fullframes/{site}/{ssid}/
    {ffid}.png                <-- if multiple versions, they coexist at top-level under slide-section-id
    {ffid}.heightmap.npy
    {ffid}.labelstudio.webp
    {ffid}.zarr/

  special/{objid}/          <-- special now doesn't care about ffid version numbers
      highres.png               this is for one-off non-object-detected highres object scans
      heightmap.npy


rois/{site}/{ssid}/

    {objid}/               <-- canonical object products; avoid duplicates from different imagery
        {roiid}.chip.png
        {roiid}.mask.png
        {roiid}.masked.png
        {roiid}.masked3d.npy 

    revisions/{roiid}/{roi_coords}/  <-- roiid allows for small variations in bbox size, revision-id DOES NOT
        {roiid}.{roi_coords}.chip.png
        masks/{mask_hash}/
            {roiid}.{mask_hash}.mask.png  
            {roiid}.{mask_hash}.masked.png
            {roiid}.{mask_hash}.masked3d.npy
            
NOTE 1:
    Candidate for ffid version usage
    dsdp596 hull (3d-data bad, has annotations)
    dsdp596 harvard-keyence (3d data good, no annotations)
    filenames different, but let's standardize to site - sample - image - version

    Later/one-day: good exercise for obj matching and for finding missing teeth after cross country travel. 
 

NOTE 2:
A physical slide may have multiple samples and imagery. We don't track that here.
But for a given sample, we do track different slide sections, eg N1of2, N2of2 for when the sample uses two holes of a slide). If the slide has another sample, the slide section may be N1of1, but no conflict because sample id is different. We don't actuall track the physical slides here though.
